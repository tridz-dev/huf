import { useEffect, useState } from 'react';
import { call } from '@/lib/frappe-sdk';
import { Input } from '../ui/input';
import { Label } from '../ui/label';
import { Switch } from '../ui/switch';
import { Textarea } from '../ui/textarea';
import { Button } from '../ui/button';
import { Badge } from '../ui/badge';

const GET_EXPOSURE_METHOD = 'huf.ai.flow.tool_exposure.api.get_flow_tool_exposure';
const SET_EXPOSURE_METHOD = 'huf.ai.flow.tool_exposure.api.set_flow_tool_exposure';
const TOOL_NAME_PATTERN = /^[A-Za-z0-9_-]{1,48}$/;

/** Server-shaped exposure state (see `get_flow_tool_exposure`). */
export interface FlowToolExposure {
  flow_id: string;
  eligible: boolean;
  reasons: string[];
  expose_as_tool: boolean;
  tool_name: string | null;
  tool_description: string | null;
  tool_requires_approval: boolean;
  exposed_version: number | null;
}

export interface ExposureForm {
  exposeAsTool: boolean;
  toolName: string;
  toolDescription: string;
  requiresApproval: boolean;
}

/** Returns a readable problem with the tool name, or null when it is acceptable (empty means default). */
export function toolNameProblem(name: string): string | null {
  const trimmed = name.trim();
  if (!trimmed) return null;
  return TOOL_NAME_PATTERN.test(trimmed)
    ? null
    : 'The tool name may only use letters, digits, underscore and dash (at most 48 characters).';
}

export function exposureFormFromState(state: FlowToolExposure): ExposureForm {
  return {
    exposeAsTool: state.expose_as_tool,
    toolName: state.tool_name ?? '',
    toolDescription: state.tool_description ?? '',
    requiresApproval: state.tool_requires_approval,
  };
}

/** Payload for `set_flow_tool_exposure`; switching exposure off clears the optional tool fields. */
export function buildExposurePayload(flowId: string, form: ExposureForm) {
  return {
    flow_id: flowId,
    expose_as_tool: form.exposeAsTool ? 1 : 0,
    tool_name: form.exposeAsTool ? form.toolName.trim() || null : null,
    tool_description: form.exposeAsTool ? form.toolDescription.trim() || null : null,
    tool_requires_approval: form.exposeAsTool && form.requiresApproval ? 1 : 0,
  };
}

export function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return 'Could not update tool exposure.';
}

interface FlowToolExposureSectionProps {
  flowId: string;
  /** Read-only viewers see the state but cannot change it. */
  canEdit?: boolean;
}

export function FlowToolExposureSection({ flowId, canEdit = true }: FlowToolExposureSectionProps) {
  const [state, setState] = useState<FlowToolExposure | null>(null);
  const [form, setForm] = useState<ExposureForm>({
    exposeAsTool: false,
    toolName: '',
    toolDescription: '',
    requiresApproval: false,
  });
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoadError(null);
    call
      .get(GET_EXPOSURE_METHOD, { flow_id: flowId })
      .then((res: { message: FlowToolExposure }) => {
        if (cancelled) return;
        setState(res.message);
        setForm(exposureFormFromState(res.message));
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoadError(errorMessage(error));
      });
    return () => {
      cancelled = true;
    };
  }, [flowId]);

  const nameProblem = toolNameProblem(form.toolName);
  const canTurnOn = state?.eligible ?? false;
  const dirty = state
    ? JSON.stringify(exposureFormFromState(state)) !== JSON.stringify(form)
    : false;

  const handleSave = async () => {
    if (nameProblem) return;
    setSaving(true);
    setSaveError(null);
    try {
      const res = await call.post(SET_EXPOSURE_METHOD, buildExposurePayload(flowId, form));
      const next = res.message as FlowToolExposure;
      setState(next);
      setForm(exposureFormFromState(next));
    } catch (error) {
      setSaveError(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  if (loadError) {
    return <p className="text-sm text-destructive">{loadError}</p>;
  }
  if (!state) {
    return <p className="text-sm text-muted-foreground">Loading tool exposure...</p>;
  }

  return (
    <section className="space-y-4" aria-label="Agent tool exposure">
      <div className="flex items-center justify-between gap-3">
        <div>
          <Label htmlFor="expose-as-tool">Expose as agent tool</Label>
          <p className="text-xs text-muted-foreground">
            Let agents call this flow as a tool. Only eligible flows can be exposed.
          </p>
        </div>
        <Switch
          id="expose-as-tool"
          checked={form.exposeAsTool}
          disabled={!canEdit || saving || (!canTurnOn && !state.expose_as_tool)}
          onCheckedChange={(checked) => setForm((prev) => ({ ...prev, exposeAsTool: checked }))}
        />
      </div>

      {!state.eligible && (
        <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm dark:bg-amber-950/30">
          <p className="font-medium">This flow cannot be exposed yet:</p>
          <ul className="list-disc pl-5">
            {state.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}

      {form.exposeAsTool && (
        <div className="space-y-3">
          <div className="space-y-1">
            <Label htmlFor="tool-name">Tool name</Label>
            <Input
              id="tool-name"
              value={form.toolName}
              placeholder="Optional, defaults to the flow name"
              disabled={!canEdit || saving}
              aria-invalid={Boolean(nameProblem)}
              onChange={(e) => setForm((prev) => ({ ...prev, toolName: e.target.value }))}
            />
            {nameProblem && <p className="text-xs text-destructive">{nameProblem}</p>}
          </div>
          <div className="space-y-1">
            <Label htmlFor="tool-description">Tool description</Label>
            <Textarea
              id="tool-description"
              value={form.toolDescription}
              disabled={!canEdit || saving}
              onChange={(e) => setForm((prev) => ({ ...prev, toolDescription: e.target.value }))}
            />
          </div>
          <div className="flex items-center gap-2">
            <Switch
              id="tool-requires-approval"
              checked={form.requiresApproval}
              disabled={!canEdit || saving}
              onCheckedChange={(checked) => setForm((prev) => ({ ...prev, requiresApproval: checked }))}
            />
            <Label htmlFor="tool-requires-approval">Require approval before each call</Label>
          </div>
          {state.exposed_version != null && (
            <Badge variant="outline">Exposed at version {state.exposed_version}</Badge>
          )}
        </div>
      )}

      {saveError && <p className="text-sm text-destructive">{saveError}</p>}

      {canEdit && (
        <div className="flex justify-end">
          <Button type="button" size="sm" onClick={handleSave} disabled={saving || !dirty || Boolean(nameProblem)}>
            {saving ? 'Saving...' : 'Save tool settings'}
          </Button>
        </div>
      )}
    </section>
  );
}
