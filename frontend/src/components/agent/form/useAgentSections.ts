/**
 * Loads an existing agent section by section and saves every dirty section sequentially.
 *
 * - Load: all nine backend sections are fetched up front (each with its own revision), merged into
 *   one form-values object, and stored as the baseline. A section that fails to load is never saved.
 * - Dirty: a section is dirty when its form fields (or its child-table state) differ from the baseline.
 * - Save: dirty sections go through update_agent_section one after another with expected_modified,
 *   re-syncing every revision after each call. Desktop access rides along with Access through its own
 *   document write. Autosave (debounced) skips a pending rename; an explicit save includes it.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { FieldErrors } from 'react-hook-form';
import { toast } from 'sonner';
import type { AutosaveState, FormError } from '@/components/builder';
import { getAgentSection, updateAgentSection, getAgentDesktopAccess, updateAgentDesktopAccess, DESKTOP_ACCESS_DOC_FIELDS, type AgentConfigSection } from '@/services/agentApi';
import { getToolFunctionsByName } from '@/services/toolApi';
import { getReadableMCPServer, type MCPServerRef } from '@/services/mcpApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import type { AgentDoc } from '@/types/agent.types';
import { writeToolDetailsSetting } from '@/components/chat/useChatAgentIdentity';
import { decisionRows, toDecisionRows } from './decisionRows';
import type { AgentFormValues } from '../types';
import {
  ALL_SECTIONS, SAVE_ORDER, SECTION_FIELDS, formValuesToDoc, isDesktopField, knowledgeRows, mapAgentDocToFormValues, mcpRows,
  pickFields, sig, skillRows, tabForField, toKnowledgeRows, toMcpRefs, toSkillRows, toolRows, type AgentMcpServerRow, type AgentToolRow, type TabKey,
} from './agentFormModel';
import type { AgentForm } from '../tabs/fields';
import type { useAgentAbilities } from './useAgentAbilities';
import { useDefaultPlanStatus } from './useDefaultPlanStatus';

type Revisions = Partial<Record<AgentConfigSection, string>>;
type SaveMode = 'auto' | 'explicit';

/** What one save pass did, so callers can tell the user exactly what is and is not stored. */
export interface SaveOutcome { saved: AgentConfigSection[]; failed?: { section: AgentConfigSection | 'form'; message: string }; local?: boolean }

function flattenErrors(errors: FieldErrors<AgentFormValues>, prefix = ''): FormError[] {
  const out: FormError[] = [];
  for (const [key, value] of Object.entries(errors as Record<string, unknown>)) {
    if (!value || key === 'ref') continue;
    const path = prefix ? `${prefix}.${key}` : key;
    const v = value as { message?: unknown } & Record<string, unknown>;
    if (typeof v.message === 'string') out.push({ fieldId: path, message: v.message });
    else out.push(...flattenErrors(v as FieldErrors<AgentFormValues>, path));
  }
  return out;
}

export interface UseAgentSectionsArgs {
  id?: string;
  isNew: boolean;
  form: AgentForm;
  abilities: ReturnType<typeof useAgentAbilities>;
  canSave: boolean;
  onRenamed: (name: string) => void;
  onTabWithError: (tab: TabKey) => void;
}

export interface ReloadResult { conflicts: string[]; partial: boolean }

export function useAgentSections({ id, isNew, form, abilities, canSave, onRenamed, onTabWithError }: UseAgentSectionsArgs) {
  const [loading, setLoading] = useState(!isNew);
  const [meta, setMeta] = useState({ isSystem: false, owner: null as string | null, lastRun: null as string | null, totalRun: null as number | null });
  const [desktopAccessStatus, setDesktopAccessStatus] = useState<'loading' | 'ready' | 'error'>('loading');
  const baselineRef = useRef<AgentFormValues | null>(null);
  /** Value a field had when the server rejected it; the error stays until that value changes. */
  const serverErrValuesRef = useRef<Record<string, unknown>>({});
  const revisionsRef = useRef<Revisions>({});
  const loadedRef = useRef<Set<AgentConfigSection>>(new Set());
  const [baselineVersion, setBaselineVersion] = useState(0);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [errors, setErrors] = useState<FormError[]>([]);
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  const savingRef = useRef(false);
  const renamedRef = useRef(false);
  const pendingRef = useRef<SaveMode | null>(null);
  const [conflictFields, setConflictFields] = useState<string[]>([]);
  const conflictRef = useRef<string[]>([]);
  const theirsRef = useRef<Record<string, unknown>>({});
  const [reloadFailed, setReloadFailed] = useState(false);
  const abilitiesRef = useRef(abilities);
  abilitiesRef.current = abilities;
  const idRef = useRef(id);
  idRef.current = id;
  // After a rename the route lags behind (navigate is async), so saves queued meanwhile must use the new name.
  const aliasRef = useRef<{ from: string; to: string } | null>(null);
  const currentId = () => { const a = aliasRef.current; return a && idRef.current === a.from ? a.to : idRef.current; };

  // ---------- load ----------
  useEffect(() => {
    if (!id || isNew) { setLoading(false); return; }
    aliasRef.current = null;
    let cancelled = false;
    baselineRef.current = null;
    loadedRef.current = new Set();
    setLoading(true);
    setDesktopAccessStatus('loading');
    (async () => {
      const results = await Promise.allSettled(ALL_SECTIONS.map((s) => getAgentSection(id, s)));
      if (cancelled) return;
      const general = results[ALL_SECTIONS.indexOf('general')];
      if (general.status === 'rejected') {
        console.error('Error loading agent:', general.reason);
        toast.error(getFrappeErrorMessage(general.reason) || 'Failed to load agent details');
        setLoading(false);
        return;
      }
      const revisions: Revisions = {};
      let merged: Partial<AgentDoc> = {};
      const failed: string[] = [];
      results.forEach((r, i) => {
        const section = ALL_SECTIONS[i];
        if (r.status === 'fulfilled') {
          revisions[section] = r.value.modified;
          loadedRef.current.add(section);
          merged = { ...merged, ...r.value.values };
        } else { failed.push(section); console.error(`Error loading ${section} section:`, r.reason); }
      });
      if (failed.length) toast.error(`Some settings could not be loaded (${failed.join(', ')}). They will not be saved.`);
      const data = { ...merged, name: general.value.name, modified: general.value.modified } as AgentDoc;

      let desktopOk = false;
      try {
        const desktop = await getAgentDesktopAccess(id);
        Object.assign(data, desktop);
        desktopOk = true;
      } catch (error) {
        console.error('Error loading desktop access:', error);
        toast.error('Failed to load desktop access settings');
      }
      if (cancelled) return;
      setDesktopAccessStatus(desktopOk ? 'ready' : 'error');

      const values = mapAgentDocToFormValues(data);
      form.reset(values);
      baselineRef.current = values;
      revisionsRef.current = revisions;
      setBaselineVersion((v) => v + 1);
      setMeta({ isSystem: data.is_system === 1, owner: data.owner ?? null, lastRun: data.last_run ?? null, totalRun: data.total_run ?? null });

      const knowledge = toKnowledgeRows(data.agent_knowledge as never);
      const skills = toSkillRows(data.agent_skill);
      abilities.hydrate({ knowledge, skills, decisions: toDecisionRows(data.decision_bindings as never) });
      const toolNames = ((data.agent_tool || []) as AgentToolRow[]).map((t) => t.tool).filter(Boolean) as string[];
      const tools = toolNames.length ? await getToolFunctionsByName(toolNames).catch((e) => { console.error('Error loading tool details:', e); return []; }) : [];
      const refs = toMcpRefs(data.agent_mcp_server as AgentMcpServerRow[] | undefined);
      const mcp: MCPServerRef[] = await Promise.all(refs.map(async (server) => {
        try {
          const doc = await getReadableMCPServer(server.mcp_server);
          if (!doc) return { ...server, mcp_enabled: undefined };
          return { ...server, server_name: doc.server_name || server.server_name || server.mcp_server, description: doc.description || server.description,
            mcp_enabled: doc.enabled === 1 ? 1 : 0, server_url: doc.server_url || server.server_url };
        } catch { return { ...server, mcp_enabled: undefined }; }
      }));
      if (cancelled) return;
      abilities.hydrate({ tools, mcp });
      setLoading(false);
    })().catch((error) => {
      console.error('Error loading agent:', error);
      if (!cancelled) { toast.error(getFrappeErrorMessage(error) || 'Failed to load agent details'); setLoading(false); }
    });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, isNew]);

  // ---------- dirty ----------
  const values = form.watch();
  const valuesSig = sig(values);
  const ab = abilities;
  const abilitiesSig = sig([toolRows(ab.tools), mcpRows(ab.mcp), knowledgeRows(ab.knowledge), skillRows(ab.skills), decisionRows(ab.decisionBindings)]);

  const fieldsFor = useCallback((section: AgentConfigSection, mode: SaveMode) =>
    SECTION_FIELDS[section].filter((f) => !(isDesktopField(f) && desktopAccessStatus !== 'ready') && !(mode === 'auto' && f === 'agent_name')),
  [desktopAccessStatus]);

  const dirtySections = useCallback((mode: SaveMode): AgentConfigSection[] => {
    const base = baselineRef.current;
    if (!base || isNew) return [];
    const current = form.getValues();
    return SAVE_ORDER.filter((section) => {
      if (!loadedRef.current.has(section)) return false;
      if (section === 'tools') return abilitiesRef.current.dirty.tools;
      if (section === 'knowledge') return abilitiesRef.current.dirty.knowledge;
      if (section === 'skills') return abilitiesRef.current.dirty.skills;
      if (section === 'decisions') return abilitiesRef.current.dirty.decisions;
      const fields = fieldsFor(section, mode);
      return sig(pickFields(current, fields)) !== sig(pickFields(base, fields));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [form, isNew, fieldsFor, baselineVersion, valuesSig, abilitiesSig]);

  // A field edit drops the alert rows for fields that now pass validation (no stale banner until the next submit).
  useEffect(() => {
    if (errors.length === 0 || savingRef.current) return;
    const ids = (Array.from(new Set(errors.map((e) => e.fieldId.split('.')[0]))) as (keyof AgentFormValues)[]).filter((id) => {
      const fe = form.formState.errors[id] as { type?: string } | undefined;
      if (fe?.type !== 'server') return true;
      return serverErrValuesRef.current[id] !== form.getValues(id);
    });
    if (ids.length === 0) return;
    let cancelled = false;
    void form.trigger(ids).then(() => {
      if (cancelled) return;
      const now = new Map(flattenErrors(form.formState.errors).map((e) => [e.fieldId, e.message]));
      setErrors((prev) => {
        const next = prev.filter((e) => now.has(e.fieldId)).map((e) => (now.get(e.fieldId) === e.message ? e : { ...e, message: now.get(e.fieldId) as string }));
        return next.length === prev.length && next.every((e, i) => e === prev[i]) ? prev : next;
      });
    });
    return () => { cancelled = true; };
    // `saving` (state) re-runs the check once an in-flight save ends, since the ref guard above does not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [valuesSig, saving]);

  const explicitDirty = dirtySections('explicit');
  const autoDirty = dirtySections('auto');
  const hasUnsaved = explicitDirty.length > 0 || saving;

  // ---------- save ----------
  const saveAll = useCallback(async (mode: SaveMode): Promise<SaveOutcome> => {
    const target0 = currentId();
    if (!target0 || isNew || !baselineRef.current || !canSave) return { saved: [], local: true };
    if (conflictRef.current.length > 0) return { saved: [], failed: { section: 'form', message: 'Resolve the conflicting changes first.' } }; // never overwrite the other user's change
    if (savingRef.current) { if (mode === 'explicit' || !pendingRef.current) pendingRef.current = mode; return { saved: [] }; }
    if (mode === 'explicit') {
      // Validate before anything else: a clean-but-invalid form (e.g. empty instructions) must still report and focus the error.
      const ok = await form.trigger();
      if (!ok) {
        const errs = flattenErrors(form.formState.errors);
        if (errs.length) {
          setErrors(errs);
          onTabWithError(tabForField(errs[0].fieldId.split('.')[0]));
          toast.error(errs.length === 1 ? 'One thing needs fixing before it can save' : `${errs.length} things need fixing before it can save`);
          return { saved: [], failed: { section: 'form', message: 'A field needs fixing first.' } };
        }
      }
    } else if (Object.keys(form.formState.errors).length > 0) await form.trigger();
    const dirty = dirtySections(mode);
    if (dirty.length === 0) {
      if (Object.keys(form.formState.errors).length === 0) setErrors([]);
      return { saved: [] };
    }
    const valid = await form.trigger();
    if (!valid) {
      const fieldSet = new Set(dirty.flatMap((s) => SECTION_FIELDS[s] as readonly string[]));
      const errs = flattenErrors(form.formState.errors).filter((e) => fieldSet.has(e.fieldId.split('.')[0]));
      if (errs.length) {
        setErrors(errs);
        if (mode === 'explicit') {
          onTabWithError(tabForField(errs[0].fieldId.split('.')[0]));
          toast.error(errs.length === 1 ? 'One thing needs fixing before it can save' : `${errs.length} things need fixing before it can save`);
        }
        return { saved: [], failed: { section: 'form', message: 'A field needs fixing first.' } };
      }
    }
    setErrors([]);
    setSaveError(null);
    savingRef.current = true;
    renamedRef.current = false;
    setSaving(true);

    const current = form.getValues();
    const doc = formValuesToDoc(current);
    // The server may fill an empty default_plan without moving the revision: only send it if the user edited it.
    const planUntouched = sig(current.default_plan) === sig(baselineRef.current.default_plan);
    const snap = { tools: [...ab.tools], mcp: [...ab.mcp], knowledge: [...ab.knowledge], skills: [...ab.skills], decisions: [...ab.decisionBindings] };
    let target = target0;
    let revision: string | undefined;
    const outcome: SaveOutcome = { saved: [] };
    let current_section: AgentConfigSection | undefined;
    const setAllRevisions = (rev: string) => { revision = rev; revisionsRef.current = Object.fromEntries(ALL_SECTIONS.map((s) => [s, rev])); };
    try {
      for (const section of dirty) {
        current_section = section;
        const expected = revision ?? revisionsRef.current[section];
        if (!expected) throw new Error('This section is not ready to save. Reload the agent and try again.');
        const fields = fieldsFor(section, mode).filter((f) => !isDesktopField(f) && !(f === 'default_plan' && planUntouched));
        let payload: Record<string, unknown>;
        if (section === 'tools') payload = { agent_tool: toolRows(snap.tools), agent_mcp_server: mcpRows(snap.mcp) };
        else if (section === 'knowledge') payload = { agent_knowledge: knowledgeRows(snap.knowledge) };
        else if (section === 'skills') payload = { agent_skill: skillRows(snap.skills) };
        else if (section === 'decisions') payload = { decision_bindings: decisionRows(snap.decisions) };
        else payload = Object.fromEntries(fields.filter((f) => f in doc).map((f) => [f, doc[f]]));

        const result = await updateAgentSection(target, section, payload as Partial<AgentDoc>, expected);
        setAllRevisions(result.modified);
        target = result.name || target;
        if (target !== target0) { renamedRef.current = true; aliasRef.current = { from: idRef.current ?? target0, to: target }; }

        const saved: Partial<AgentFormValues> = pickFields(current, fields) as Partial<AgentFormValues>;
        if (section === 'permissions' && desktopAccessStatus === 'ready') {
          const base = baselineRef.current!;
          const changed = DESKTOP_ACCESS_DOC_FIELDS.some((f) => current[f as keyof AgentFormValues] !== base[f as keyof AgentFormValues]);
          if (changed) {
            const modified = await updateAgentDesktopAccess(target, Object.fromEntries(DESKTOP_ACCESS_DOC_FIELDS.map((f) => [f, doc[f]])));
            if (modified) setAllRevisions(modified);
            Object.assign(saved, pickFields(current, DESKTOP_ACCESS_DOC_FIELDS as unknown as (keyof AgentFormValues)[]));
          }
        }
        baselineRef.current = { ...baselineRef.current!, ...saved } as AgentFormValues;
        if (section === 'tools') abilitiesRef.current.markSaved({ tools: snap.tools, mcp: snap.mcp });
        else if (section === 'knowledge') abilitiesRef.current.markSaved({ knowledge: snap.knowledge });
        else if (section === 'skills') abilitiesRef.current.markSaved({ skills: snap.skills });
        else if (section === 'decisions') abilitiesRef.current.markSaved({ decisions: snap.decisions });
        else if (section === 'advanced') writeToolDetailsSetting(target, !!current.show_tool_execution_details);
        setBaselineVersion((v) => v + 1);
        outcome.saved.push(section);
      }
      setSavedAt(new Date());
    } catch (error) {
      console.error('Error saving agent:', error);
      const message = getFrappeErrorMessage(error) || (error as Error)?.message || "Couldn't save";
      setSaveError(message);
      if (current_section === 'general' && /exists|already|duplicate/i.test(message) && String(form.getValues('agent_name') ?? '').trim() !== target0) {
        const plain = message.replace(/<[^>]*>/g, '');
        serverErrValuesRef.current.agent_name = form.getValues('agent_name');
        form.setError('agent_name', { type: 'server', message: plain });
        setErrors([{ fieldId: 'agent_name', message: plain }]);
      }
      outcome.failed = { section: current_section ?? 'form', message };
      toast.error(`Couldn't save: ${message}`);
      // A concurrent edit (TimestampMismatchError): fetch the latest now so the banner offers Keep mine / Use theirs at once.
      // Skipped after a rename in this save: the reload would target the old, now-missing name; the navigation to the new name reloads.
      if (/modified|timestamp|changed|conflict/i.test(message) && !(renamedRef.current && target !== target0)) {
        void reloadRef.current().catch((e) => console.error('Reload after conflict failed:', e));
      }
    } finally {
      // Navigate to the new name only once every dirty section has been attempted, so a later section failing does not unmount the form mid-save.
      if (renamedRef.current && target !== target0) onRenamed(target);
      savingRef.current = false;
      setSaving(false);
      if (pendingRef.current) { const next = pendingRef.current; pendingRef.current = null; window.setTimeout(() => void saveRef.current(next), 0); }
    }
    return outcome;
  }, [ab.tools, ab.mcp, ab.knowledge, ab.skills, ab.decisionBindings, canSave, desktopAccessStatus, dirtySections, fieldsFor, form, isNew, onRenamed, onTabWithError]);
  const saveRef = useRef(saveAll);
  saveRef.current = saveAll;
  /** Save right now (no debounce) after an attach action: waits out an in-flight save, only validates what is dirty. */
  const persistNow = useCallback(async (): Promise<SaveOutcome> => {
    for (let i = 0; i < 60 && savingRef.current; i++) await new Promise((r) => window.setTimeout(r, 100));
    return saveRef.current('auto');
  }, []);
  const reloadRef = useRef<() => Promise<ReloadResult>>(async () => ({ conflicts: [], partial: false }));

  // Debounced autosave: waits for a pause in editing, never loops on an error (it only re-arms on a change).
  useEffect(() => {
    if (!canSave || loading || autoDirty.length === 0) return;
    const timer = window.setTimeout(() => void saveRef.current('auto'), 1500);
    return () => window.clearTimeout(timer);
  }, [canSave, loading, autoDirty.length, valuesSig, abilitiesSig]);

  // Leaving the page with unsaved edits (tab close / reload).
  useEffect(() => {
    if (!hasUnsaved) return;
    const handler = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [hasUnsaved]);

  const conflict = !!saveError && /modified|timestamp|changed|conflict/i.test(saveError);

  /**
   * Refetch every loaded section, adopt the fresh revisions and rebase: fields the user did not touch take the
   * server value, fields only the user changed stay as edited, fields both changed are reported (local edit kept).
   */
  const reloadLatest = useCallback(async (): Promise<ReloadResult> => {
    const target = currentId();
    const base = baselineRef.current;
    if (!target || isNew || !base) return { conflicts: [], partial: false };
    const sections = ALL_SECTIONS.filter((s) => loadedRef.current.has(s));
    const results = await Promise.allSettled(sections.map((s) => getAgentSection(target, s)));
    const revisions: Revisions = { ...revisionsRef.current };
    let merged: Partial<AgentDoc> = {};
    const fetched = new Set<AgentConfigSection>();
    results.forEach((r, i) => {
      if (r.status !== 'fulfilled') return;
      revisions[sections[i]] = r.value.modified;
      merged = { ...merged, ...r.value.values };
      fetched.add(sections[i]);
    });
    const partial = fetched.size < sections.length;
    const server = mapAgentDocToFormValues(merged as AgentDoc) as unknown as Record<string, unknown>;
    const current = form.getValues() as unknown as Record<string, unknown>;
    const old = base as unknown as Record<string, unknown>;
    const nextBase: Record<string, unknown> = { ...old };
    const conflicts: string[] = [];
    const theirs: Record<string, unknown> = {};
    for (const section of fetched) {
      for (const f of SECTION_FIELDS[section]) {
        if (isDesktopField(f)) continue;
        const key = f as string;
        nextBase[key] = server[key];
        const localDirty = sig(current[key]) !== sig(old[key]);
        const serverChanged = sig(server[key]) !== sig(old[key]);
        if (!serverChanged) continue;
        if (localDirty) { if (sig(current[key]) !== sig(server[key])) { conflicts.push(key); theirs[key] = server[key]; } }
        else form.setValue(f as never, server[key] as never, { shouldDirty: false });
      }
    }
    revisionsRef.current = revisions;
    baselineRef.current = nextBase as unknown as AgentFormValues;
    setBaselineVersion((v) => v + 1);
    if (partial) {
      // Some sections failed: keep the existing error/conflicts visible and do not let the caller save.
      setReloadFailed(true);
      const merged2 = Array.from(new Set([...conflictRef.current, ...conflicts]));
      conflictRef.current = merged2; theirsRef.current = { ...theirsRef.current, ...theirs }; setConflictFields(merged2);
      return { conflicts: merged2, partial };
    }
    setReloadFailed(false);
    conflictRef.current = conflicts; theirsRef.current = theirs; setConflictFields(conflicts);
    setSaveError(null);
    return { conflicts, partial };
  }, [form, isNew]);

  reloadRef.current = reloadLatest;

  // A generated default plan is written server-side without touching the agent revision; pull it in through the
  // normal rebase so an untouched default_plan is adopted silently and never shows up as the user's conflict.
  useDefaultPlanStatus(id, !isNew && !loading && !!values.enable_multi_run && !(values.default_plan || []).length,
    () => { void reloadRef.current().catch((e) => console.error('Reload after plan generation failed:', e)); });

  const applyChoice = useCallback((field: string, choice: 'mine' | 'theirs') => {
    if (choice === 'theirs') form.setValue(field as never, theirsRef.current[field] as never, { shouldDirty: false });
    const left = conflictRef.current.filter((f) => f !== field);
    conflictRef.current = left; setConflictFields(left);
  }, [form]);
  // "Keep mine" force-saves the local version right away against the freshly fetched revision.
  const saveAfterResolve = useCallback(() => {
    if (conflictRef.current.length === 0) { setSaveError(null); window.setTimeout(() => void saveRef.current('explicit'), 0); }
  }, []);
  const resolveConflict = useCallback((field: string, choice: 'mine' | 'theirs') => {
    applyChoice(field, choice);
    if (choice === 'mine') saveAfterResolve();
  }, [applyChoice, saveAfterResolve]);
  const resolveAllConflicts = useCallback((choice: 'mine' | 'theirs') => {
    for (const f of [...conflictRef.current]) applyChoice(f, choice);
    if (choice === 'mine') saveAfterResolve();
  }, [applyChoice, saveAfterResolve]);

  const retry = useCallback(async () => {
    if (conflict || conflictRef.current.length) {
      try {
        const r = await reloadLatest();
        if (r.partial || r.conflicts.length) return; // wait for the user to resolve; never auto-save
      } catch (e) { console.error('Reload before retry failed:', e); return; }
    }
    await saveAll('explicit');
  }, [conflict, reloadLatest, saveAll]);

  const status: AutosaveState = saving ? 'saving' : saveError || errors.length || conflictFields.length || reloadFailed ? 'error' : explicitDirty.length ? 'dirty' : savedAt ? 'saved' : 'idle';
  const errorText = errors.length ? 'Fix the highlighted fields' : conflictFields.length ? 'Resolve the conflicts to save' : reloadFailed ? "Couldn't reload the latest version" : conflict ? 'Someone else changed this' : undefined;

  return {
    loading, ...meta, owner: meta.owner, desktopAccessStatus, status, errorText, errors, setErrors, savedAt, hasUnsaved,
    saveNow: async () => { await saveAll('explicit'); }, persistNow, retry, conflict, conflictFields, reloadLatest, reloadFailed, resolveConflict, resolveAllConflicts,
    persistedAllowChat: baselineRef.current?.allow_chat ?? false,
    persistedMultiRun: baselineRef.current?.enable_multi_run ?? false, baselineVersion,
  };
}
