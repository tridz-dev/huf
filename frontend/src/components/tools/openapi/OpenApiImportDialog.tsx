import { useEffect, useMemo, useState } from 'react';
import { Label } from '@/components/ui/label';
import { NativeSelect } from '@/components/ui/select';
import { toast } from 'sonner';
import { Dialog, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { DialogScrollContent, DialogScrollFooter, DialogScrollHeader } from '@/components/ui/dialog-scroll';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Badge } from '@/components/ui/badge';
import { Checkbox } from '@/components/ui/checkbox';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  commitOpenApi,
  listAuthProfiles,
  previewOpenApi,
  testOpenApiOperation,
  type OpenApiCommitResult,
  type OpenApiKind,
  type OpenApiPreview,
  type OpenApiSourceType,
} from '@/services/openapi/openApiImportApi';
import {
  defaultSelection,
  effectiveKind,
  filterOperations,
  groupByTag,
  overridesFor,
  setOverride,
  toggleSelection,
} from './openApiImport.utils';

type Step = 'source' | 'endpoints' | 'commit' | 'done';
const KINDS: OpenApiKind[] = ['read', 'write', 'destructive'];
const KIND_BADGE: Record<OpenApiKind, 'pill-success' | 'outline' | 'destructive'> = {
  read: 'pill-success',
  write: 'outline',
  destructive: 'destructive',
};

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Called after tools were created/updated so the host can reload its tool list. */
  onImported: (result: OpenApiCommitResult) => void;
}

export function OpenApiImportDialog({ open, onOpenChange, onImported }: Props) {
  const [step, setStep] = useState<Step>('source');
  const [sourceType, setSourceType] = useState<OpenApiSourceType>('Paste');
  const [specText, setSpecText] = useState('');
  const [sourceUrl, setSourceUrl] = useState('');
  const [preview, setPreview] = useState<OpenApiPreview | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [overrides, setOverrides] = useState<Record<string, OpenApiKind>>({});
  const [query, setQuery] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [authProfile, setAuthProfile] = useState('');
  const [profiles, setProfiles] = useState<{ name: string; base_url_origin?: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<OpenApiCommitResult | null>(null);
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setStep('source'); setSpecText(''); setSourceUrl(''); setPreview(null); setSelected(new Set());
    setOverrides({}); setQuery(''); setBaseUrl(''); setAuthProfile(''); setResult(null); setTestResults({});
    listAuthProfiles().then(setProfiles);
  }, [open]);

  const source = { source_type: sourceType, spec_text: sourceType === 'URL' ? undefined : specText, source_url: sourceType === 'URL' ? sourceUrl : undefined };
  const canPreview = sourceType === 'URL' ? sourceUrl.trim() !== '' : specText.trim() !== '';
  const groups = useMemo(() => groupByTag(filterOperations(preview?.operations ?? [], query)), [preview, query]);
  const hasUnconfirmedBreaking = result?.status === 'Update Pending';

  async function run<T>(fn: () => Promise<T>, onOk: (v: T) => void) {
    setBusy(true);
    try { onOk(await fn()); } catch (e) { toast.error(getFrappeErrorMessage(e) || 'Request failed'); } finally { setBusy(false); }
  }

  const doPreview = () => run(() => previewOpenApi(source, overrides), (p) => {
    setPreview(p);
    setSelected(defaultSelection(p.operations, overrides));
    setBaseUrl((b) => b || p.servers[0] || '');
    setStep('endpoints');
  });

  const doCommit = (acknowledge = false) => run(
    () => commitOpenApi({
      ...source, selected_operation_ids: [...selected], base_url: baseUrl.trim(),
      auth_profile: authProfile || undefined, overrides: overridesFor(overrides, selected),
      expected_spec_hash: preview?.spec_hash, import_name: result?.import,
      acknowledge_breaking: acknowledge ? 1 : 0,
    }),
    (r) => {
      setResult(r); setStep('done');
      if (r.status === 'Imported') { onImported(r); toast.success(`Imported ${r.tools.length} tool(s)`); }
    },
  );

  const doTest = (tool: string, kind: OpenApiKind) => run(
    () => testOpenApiOperation(tool, kind === 'read'),
    (r) => setTestResults((t) => ({ ...t, [tool]: r.denied ? 'Needs confirmation (can change data)' : r.success === false ? `Failed: ${r.error ?? 'error'}` : 'OK' })),
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogScrollContent className="max-w-3xl">
        <DialogScrollHeader>
          <DialogTitle>Import from OpenAPI</DialogTitle>
          <DialogDescription>
            {step === 'source' && 'Provide an OpenAPI 3.x spec (JSON or YAML).'}
            {step === 'endpoints' && 'Choose the endpoints to import. Destructive operations start unselected.'}
            {step === 'commit' && 'Choose the server and optional auth profile.'}
            {step === 'done' && 'Import result.'}
          </DialogDescription>
        </DialogScrollHeader>

        <div className="space-y-3 px-6 pb-4">
          {step === 'source' && (
            <>
              <div className="flex gap-2">
                {(['Paste', 'URL', 'Upload'] as OpenApiSourceType[]).map((t) => (
                  <Button key={t} size="sm" variant={sourceType === t ? 'default' : 'outline'} onClick={() => setSourceType(t)}>{t}</Button>
                ))}
              </div>
              {sourceType === 'URL' ? (
                <Input aria-label="Spec URL" placeholder="https://example.com/openapi.json" value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} />
              ) : (
                <>
                  {sourceType === 'Upload' && (
                    <Input aria-label="Spec file" type="file" accept=".json,.yaml,.yml" onChange={async (e) => { const f = e.target.files?.[0]; if (f) setSpecText(await f.text()); }} />
                  )}
                  <Textarea aria-label="Spec content" rows={10} className="font-mono text-xs" value={specText} onChange={(e) => setSpecText(e.target.value)} />
                </>
              )}
            </>
          )}

          {step === 'endpoints' && preview && (
            <>
              <Input aria-label="Search endpoints" placeholder="Search endpoints" value={query} onChange={(e) => setQuery(e.target.value)} />
              {preview.warnings.length > 0 && <Alert><AlertDescription>{preview.warnings.slice(0, 3).join('; ')}</AlertDescription></Alert>}
              {groups.map(([tag, ops]) => (
                <section key={tag}>
                  <h3 className="pb-1 text-xs font-semibold uppercase text-steel">{tag}</h3>
                  {ops.map((op) => {
                    const kind = effectiveKind(op, overrides);
                    const unsupported = op.unsupported.length > 0;
                    return (
                      <div key={op.operation_id} className="flex items-center gap-2 py-1 text-sm">
                        <Checkbox aria-label={`Select ${op.operation_id}`} disabled={unsupported} checked={selected.has(op.operation_id)} onCheckedChange={(c) => setSelected((s) => toggleSelection(s, op, c === true))} />
                        <Badge variant="outline">{op.method}</Badge>
                        <span className="min-w-0 flex-1 truncate" title={op.summary || op.path}>{op.path}</span>
                        {unsupported ? <Badge variant="outline" title={op.unsupported.join('; ')}>unsupported</Badge> : (
                          <>
                            <Badge variant={KIND_BADGE[kind]} title={op.reasons.join('; ')}>{kind}</Badge>
                            <NativeSelect size="sm" aria-label={`Risk for ${op.operation_id}`} value={kind} onChange={(e) => setOverrides((o) => setOverride(o, op, e.target.value as OpenApiKind))}>
                              {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
                            </NativeSelect>
                          </>
                        )}
                      </div>
                    );
                  })}
                </section>
              ))}
            </>
          )}

          {step === 'commit' && (
            <>
              <Label className="block">Base URL
                <Input aria-label="Base URL" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} list="openapi-servers" />
                <datalist id="openapi-servers">{preview?.servers.map((s) => <option key={s} value={s} />)}</datalist>
              </Label>
              <Label className="block">Auth profile
                <NativeSelect aria-label="Auth profile" className="mt-1 w-full" value={authProfile} onChange={(e) => setAuthProfile(e.target.value)}>
                  <option value="">None</option>
                  {profiles.map((p) => <option key={p.name} value={p.name}>{p.name}{p.base_url_origin ? ` (${p.base_url_origin})` : ''}</option>)}
                </NativeSelect>
              </Label>
              <p className="text-xs text-steel">Write and destructive tools will require confirmation when an agent calls them.</p>
            </>
          )}

          {step === 'done' && result && (
            <>
              {hasUnconfirmedBreaking ? (
                <Alert>
                  <AlertDescription>
                    This update has {result.breaking_changes.length} breaking change(s) and nothing was changed.
                    <ul className="list-disc pl-5">
                      {result.breaking_changes.map((c, i) => <li key={i}>{c.operation_id}: {String(c.message ?? c.category ?? 'breaking')}</li>)}
                    </ul>
                    {(result.affected ?? []).map((a) => <div key={a.tool}>{a.tool} is used by: {a.agents.join(', ') || 'no agents'}</div>)}
                  </AlertDescription>
                </Alert>
              ) : (
                result.tools.map((t) => (
                  <div key={t.tool} className="flex items-center gap-2 text-sm">
                    <span className="flex-1 truncate">{t.tool}</span>
                    <Badge variant={KIND_BADGE[t.kind]}>{t.kind}</Badge>
                    <span className="text-xs text-steel">{testResults[t.tool]}</span>
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => doTest(t.tool, t.kind)}>Test</Button>
                  </div>
                ))
              )}
              {result.skipped.map((s) => <div key={s.operation_id} className="text-xs text-steel">Skipped {s.operation_id}: {s.reason}</div>)}
            </>
          )}
        </div>

        <DialogScrollFooter className="justify-between sm:justify-between">
          <Button variant="outline" onClick={() => (step === 'endpoints' ? setStep('source') : step === 'commit' ? setStep('endpoints') : onOpenChange(false))}>
            {step === 'source' || step === 'done' ? 'Close' : 'Back'}
          </Button>
          {step === 'source' && <Button disabled={!canPreview || busy} onClick={doPreview}>Preview</Button>}
          {step === 'endpoints' && <Button disabled={selected.size === 0} onClick={() => setStep('commit')}>Next ({selected.size})</Button>}
          {step === 'commit' && <Button disabled={busy || !baseUrl.trim()} onClick={() => doCommit()}>Import</Button>}
          {step === 'done' && hasUnconfirmedBreaking && <Button disabled={busy} onClick={() => doCommit(true)}>Acknowledge and update</Button>}
        </DialogScrollFooter>
      </DialogScrollContent>
    </Dialog>
  );
}
