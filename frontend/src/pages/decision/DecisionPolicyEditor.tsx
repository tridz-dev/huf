import { relevantTemplates } from '@/components/decision/policy/deploymentPickers';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { toast } from 'sonner';
import { AlertTriangle, ExternalLink, Loader2 } from 'lucide-react';
import { PageFrame } from '@/layouts/PageFrame';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Textarea } from '@/components/ui/textarea';
import { Switch } from '@/components/ui/switch';
import { Label } from '@/components/ui/label';
import { PublishPolicyDialog } from '@/components/decision/policy/PublishPolicyDialog';
import { formatVersion } from '@/components/decision/policy/versionFormat';
import { HelperText } from '@/components/decision/HelperText';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { db, call } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { handleFrappeError } from '@/lib/frappe-error';
import { useDecisionCapabilities } from '@/components/decision/capabilities/useDecisionCapabilities';
import { QuestionBuilder, newPolicyDefinition, type PolicyDefinition } from '@/components/decision/QuestionBuilder';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { listDecisionModels, validatePolicyDefinition, setApiAccess, type DecisionModel } from '@/services/decision/decisionApi';

export { DecisionPolicyEditor };
export default DecisionPolicyEditor;

import { PURPOSE_OPTIONS, type DecisionPolicyDoc, type PolicyVersionRow } from '@/components/decision/policy/policyEditorTypes';
import { PolicySidePanels } from '@/components/decision/policy/PolicySidePanels';
import { NewPolicyForm } from '@/components/decision/policy/NewPolicyForm';

function emptyDefinition(policyId: string): PolicyDefinition {
  return { policy_id: policyId, questions: [], state_bindings: [] };
}

function parseDefinition(policyId: string, raw?: string): PolicyDefinition {
  // A policy with no definition yet starts from the same real defaults as a new one.
  if (!raw) return newPolicyDefinition(policyId);
  try {
    const parsed = JSON.parse(raw) as Partial<PolicyDefinition>;
    return {
      policy_id: parsed.policy_id || policyId,
      questions: parsed.questions || [],
      state_bindings: parsed.state_bindings || [],
      version: parsed.version,
      minimum_confidence: parsed.minimum_confidence,
      fallback_action: parsed.fallback_action,
      store_state: parsed.store_state,
      max_state_bytes: parsed.max_state_bytes,
      required_modalities: parsed.required_modalities,
    };
  } catch {
    return emptyDefinition(policyId);
  }
}

function DecisionPolicyEditor() {
  const { name } = useParams<{ name: string }>();
  const navigate = useNavigate();
  const { canAuthor, canAdmin: isAdmin } = useDecisionCapabilities();
  const isNew = !name || name === 'new';

  const [loading, setLoading] = useState(!isNew);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [confirmPublish, setConfirmPublish] = useState(false);
  const [enableOnPublish, setEnableOnPublish] = useState(true);
  const [doc, setDoc] = useState<DecisionPolicyDoc | null>(null);
  const [versions, setVersions] = useState<PolicyVersionRow[]>([]);
  const [models, setModels] = useState<DecisionModel[]>([]);

  // New-policy form fields (used only while isNew).
  const [newPolicyName, setNewPolicyName] = useState('');
  const [newPurpose, setNewPurpose] = useState('Generic');
  const [newModel, setNewModel] = useState('');
  const [newDescription, setNewDescription] = useState('');
  const [newDefinitionJson, setNewDefinitionJson] = useState<string | undefined>(undefined);
  const [templates, setTemplates] = useState<DecisionPolicyDoc[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(null);

  // Existing-policy editable state.
  const [purpose, setPurpose] = useState('Generic');
  const [defaultModel, setDefaultModel] = useState('');
  const [description, setDescription] = useState('');
  const [allowApiAccess, setAllowApiAccess] = useState(false);
  const [enabled, setEnabled] = useState(true);
  const [definition, setDefinition] = useState<PolicyDefinition>(emptyDefinition('new-policy'));

  const load = useCallback(async () => {
    if (isNew || !name) return;
    setLoading(true);
    try {
      const [policyDoc, versionRows] = await Promise.all([
        db.getDoc(doctype['Decision Policy'], name) as Promise<DecisionPolicyDoc>,
        db.getDocList(doctype['Decision Policy Version'], {
          fields: ['name', 'version_number', 'status', 'published_at'],
          filters: [['policy', '=', name]],
          orderBy: { field: 'version_number', order: 'desc' },
          limit: 100,
        }) as Promise<PolicyVersionRow[]>,
      ]);
      setDoc(policyDoc);
      setVersions(versionRows);
      setPurpose(policyDoc.purpose || 'Generic');
      setDefaultModel(policyDoc.default_model || '');
      setDescription(policyDoc.description || '');
      setAllowApiAccess(Boolean(policyDoc.allow_api_access));
      setEnabled(policyDoc.enabled !== 0);
      setDefinition(parseDefinition(policyDoc.name, policyDoc.definition_json));
    } catch (error) {
      handleFrappeError(error, `Error loading decision policy ${name}`);
    } finally {
      setLoading(false);
    }
  }, [isNew, name]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    listDecisionModels()
      .then(setModels)
      .catch((error) => handleFrappeError(error, 'Error loading decision models'));
  }, []);

  // "Start from a template" -- seeded example policies that were never published
  // (current_version unset), offered on the New policy screen (PLAN.md §3.4/§5.3).
  useEffect(() => {
    if (!isNew) return;
    setTemplatesLoading(true);
    db.getDocList(doctype['Decision Policy'], {
      fields: ['name', 'policy_name', 'purpose', 'default_model', 'description', 'definition_json'],
      filters: [['current_version', '=', '']],
      orderBy: { field: 'modified', order: 'desc' },
      limit: 20,
    })
      .then((rows) => setTemplates(relevantTemplates(rows as DecisionPolicyDoc[])))
      .catch((error) => handleFrappeError(error, 'Error loading policy templates'))
      .finally(() => setTemplatesLoading(false));
  }, [isNew]);

  function applyTemplate(template: DecisionPolicyDoc) {
    setSelectedTemplate(template.name);
    setNewPurpose(template.purpose || 'Generic');
    setNewModel(template.default_model || '');
    setNewDescription(template.description || '');
    setNewDefinitionJson(template.definition_json);
  }

  const modelsByName = useMemo(() => Object.fromEntries(models.map((m) => [m.name, m])), [models]);

  const selectedModel = isNew ? newModel : defaultModel;
  const unreachable = useMemo(() => {
    if (!isAdmin || !selectedModel) return false;
    const model = modelsByName[selectedModel];
    if (!model || !model.deployments) return false;
    return !model.deployments.some((d) => d.enabled);
  }, [isAdmin, selectedModel, modelsByName]);

  const latestVersion = versions[0];
  const publishedVersion = versions.find((v) => v.status === 'Published');

  async function handleCreate() {
    if (!newPolicyName.trim()) {
      toast.error('Policy name is required');
      return;
    }
    setSaving(true);
    try {
      const trimmedName = newPolicyName.trim();
      // No template: seed the starter definition so the new policy carries real defaults
      // (fallback_action, store_state, a starter question and binding) from the first save.
      let definitionJson: string | undefined =
        newDefinitionJson ?? JSON.stringify(newPolicyDefinition(trimmedName));
      if (definitionJson) {
        try {
          const parsed = JSON.parse(definitionJson) as Partial<PolicyDefinition>;
          definitionJson = JSON.stringify({ ...parsed, policy_id: trimmedName });
        } catch {
          definitionJson = undefined;
        }
      }
      const created = (await db.createDoc(doctype['Decision Policy'], {
        policy_name: trimmedName,
        purpose: newPurpose,
        default_model: newModel || undefined,
        description: newDescription || undefined,
        definition_json: definitionJson,
      })) as DecisionPolicyDoc;
      toast.success('Policy created');
      navigate(`/decisions/${encodeURIComponent(created.name)}`, { replace: true });
    } catch (error) {
      handleFrappeError(error, 'Error creating decision policy');
    } finally {
      setSaving(false);
    }
  }

  async function handleSave() {
    if (!doc) return;
    if (definition.questions.length === 0) {
      toast.error('Add at least one question before saving');
      return;
    }
    setSaving(true);
    try {
      const result = await validatePolicyDefinition({ ...definition, policy_id: doc.name });
      if (!result.valid) {
        toast.error(result.message || 'Invalid policy definition');
        setSaving(false);
        return;
      }
      const updated = (await db.updateDoc(doctype['Decision Policy'], doc.name, {
        purpose,
        default_model: defaultModel || undefined,
        description: description || undefined,
        enabled: enabled ? 1 : 0,
        definition_json: JSON.stringify({ ...definition, policy_id: doc.name }),
      })) as DecisionPolicyDoc;
      setDoc(updated);
      toast.success('Draft saved');
    } catch (error) {
      handleFrappeError(error, 'Error saving decision policy');
    } finally {
      setSaving(false);
    }
  }

  async function handleApiAccess(next: boolean) {
    if (!doc) return;
    setAllowApiAccess(next);
    try {
      await setApiAccess(doc.name, next);
      toast.success(next ? 'API access allowed' : 'API access turned off');
    } catch {
      setAllowApiAccess(!next);
    }
  }

  async function handlePublish() {
    if (!doc) return;
    setConfirmPublish(false);
    setPublishing(true);
    try {
      const enable = enableOnPublish && !enabled;
      await call.post('huf.ai.decision.api.publish_policy_version', { policy: doc.name, enable: enable ? 1 : 0 });
      toast.success(enable ? 'Policy published and enabled' : 'Policy published');
      await load();
    } catch (error) {
      handleFrappeError(error, `Error publishing ${doc.name}`);
    } finally {
      setPublishing(false);
    }
  }

  if (isNew) {
    return (
      <PageFrame title="New policy">
        <RuntimeDisabledBanner />
        <NewPolicyForm
          canAuthor={canAuthor}
          saving={saving}
          models={models}
          templates={templates}
          templatesLoading={templatesLoading}
          selectedTemplate={selectedTemplate}
          onApplyTemplate={applyTemplate}
          name={newPolicyName}
          onNameChange={setNewPolicyName}
          purpose={newPurpose}
          onPurposeChange={setNewPurpose}
          model={newModel}
          onModelChange={setNewModel}
          description={newDescription}
          onDescriptionChange={setNewDescription}
          onCreate={handleCreate}
          onCancel={() => navigate('/decisions')}
        />
      </PageFrame>
    );
  }

  if (loading) {
    return (
      <PageFrame title="Decision policy">
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-6 w-6 animate-spin text-steel-soft" />
        </div>
      </PageFrame>
    );
  }

  if (!doc) {
    return (
      <PageFrame title="Decision policy">
        <Alert variant="destructive" className="max-w-2xl">
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>Not found</AlertTitle>
          <AlertDescription>Decision policy "{name}" could not be loaded.</AlertDescription>
        </Alert>
      </PageFrame>
    );
  }

  const readOnly = !canAuthor;
  const statusLabel = publishedVersion
    ? `Published ${formatVersion(publishedVersion.version_number)}`
    : latestVersion
      ? `${latestVersion.status} ${formatVersion(latestVersion.version_number)}`
      : 'Draft';

  return (
    <PageFrame
      title={doc.policy_name || doc.name}
      badge={<Badge variant={publishedVersion ? 'success' : 'outline'}>{statusLabel}</Badge>}
      actions={
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() =>
              navigate(
                `/playground?mode=decision&policy=${encodeURIComponent(doc.name)}${
                  defaultModel ? `&model=${encodeURIComponent(defaultModel)}` : ''
                }`
              )
            }
          >
            Run in Playground
            <ExternalLink className="ml-1.5 h-3.5 w-3.5" />
          </Button>
          <Button variant="outline" size="sm" onClick={() => navigate(`/decision-policies/${encodeURIComponent(doc.name)}/versions`)}>
            Versions
          </Button>
          <Button variant="outline" size="sm" onClick={() => navigate(`/decision-policies/${encodeURIComponent(doc.name)}/replay`)}>
            Replay
          </Button>
          {canAuthor && (
            <Button variant="outline" size="sm" onClick={handleSave} disabled={saving}>
              {saving && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
              Save
            </Button>
          )}
          {isAdmin && (
            <Tooltip>
              <TooltipTrigger asChild>
                <span>
                  <Button size="sm" onClick={() => setConfirmPublish(true)} disabled={publishing || definition.questions.length === 0}>
                    {publishing && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
                    Publish
                  </Button>
                </span>
              </TooltipTrigger>
              <TooltipContent>
                Publishes the saved draft as a new immutable version. The previous published
                version is retired; runs already pinned to it keep using it.
              </TooltipContent>
            </Tooltip>
          )}
        </div>
      }
    >
      <PublishPolicyDialog
        open={confirmPublish}
        onOpenChange={setConfirmPublish}
        policyTitle={doc.policy_name || doc.name}
        publishedVersion={publishedVersion ? publishedVersion.version_number : null}
        enabled={enabled}
        enableOnPublish={enableOnPublish}
        onEnableOnPublishChange={setEnableOnPublish}
        onConfirm={handlePublish}
      />
      <RuntimeDisabledBanner />
      {readOnly && (
        <Alert className="mb-4">
          <AlertTitle>Read-only</AlertTitle>
          <AlertDescription>
            You have run access but not author access to this policy. Ask a Decision Runtime
            author or admin to make changes.
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(300px,360px)]">
        {/* Input column */}
        <div className="min-w-0 space-y-6">
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <Label size="eyebrow">Purpose</Label>
              <Select value={purpose} onValueChange={setPurpose} disabled={readOnly}>
                <SelectTrigger className="mt-1.5">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {PURPOSE_OPTIONS.map((p) => (
                    <SelectItem key={p} value={p}>
                      {p}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <HelperText className="mt-1.5">
                What kind of decision this is used for.
              </HelperText>
            </div>

            <div>
              <Label size="eyebrow">Model</Label>
              <Select value={defaultModel} onValueChange={setDefaultModel} disabled={readOnly}>
                <SelectTrigger className="mt-1.5">
                  <SelectValue placeholder="Choose a decision model" />
                </SelectTrigger>
                <SelectContent>
                  {models.map((m) => (
                    <SelectItem key={m.name} value={m.name}>
                      {m.display_name || m.model_name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <HelperText className="mt-1.5">
                The decision model this policy asks by default.
              </HelperText>
              {unreachable && (
                <Alert variant="warning" className="mt-2">
                  <AlertTriangle className="h-4 w-4" />
                  <AlertDescription>
                    This model has no enabled deployment. Publishing is still allowed, but runs
                    will fail until one is enabled on the Decision tab.
                  </AlertDescription>
                </Alert>
              )}
            </div>
          </div>

          <div>
            <Label size="eyebrow">Description</Label>
            <Textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={2}
              disabled={readOnly}
              placeholder="e.g. Flags support tickets that need urgent attention."
              className="mt-1.5"
            />
          </div>

          <div className="border-t border-line pt-6">
            <Label size="eyebrow">Questions</Label>
            <div className="mt-3">
              <QuestionBuilder value={definition} onChange={setDefinition} readOnly={readOnly} />
            </div>
          </div>

          {isAdmin && (
            <div className="border-t border-line pt-6 space-y-3">
              <Label size="eyebrow">API access</Label>
              <div className="flex items-center gap-3">
                <Switch checked={allowApiAccess} onCheckedChange={handleApiAccess} disabled={!isAdmin} aria-label="Allow external API calls" />
                <span className="text-sm text-ink">Allow external API calls</span>
              </div>
              <HelperText>
                When enabled, this policy can be called through the public Decision API using an
                API key, not just from inside Huf. Requires the policy to be published.
              </HelperText>

              <div className="flex items-center gap-3 pt-2">
                <Switch id="policy-enabled" checked={enabled} onCheckedChange={setEnabled} disabled={readOnly} />
                <Label htmlFor="policy-enabled" className="text-sm text-ink">Enabled</Label>
              </div>
              <HelperText>
                The Enabled switch is saved with the draft (use Save). A published policy that is not enabled is
                still skipped everywhere. Disabling this policy makes every binding, flow node, and automation using it take
                its fallback path instead of calling the model.
              </HelperText>
            </div>
          )}
        </div>

        {/* Consequence column */}
        <PolicySidePanels definition={definition} versions={versions} />
      </div>
    </PageFrame>
  );
}
