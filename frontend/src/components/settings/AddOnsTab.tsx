import { useEffect, useMemo, useState } from 'react';
import { Bot, ExternalLink, RefreshCw } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { call } from '@/lib/frappe-sdk';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import {
  getDeskAiSettings,
  saveDeskAiSettings,
} from '@/services/deskAiSettingsApi';
import type {
  DeskAiSettings,
  DeskAiSettingsResponse,
} from '@/services/deskAiSettingsApi';

const ACTION_OPTIONS = [
  { value: 'navigate', label: 'Open Desk routes' },
  { value: 'record_read', label: 'Read records' },
  { value: 'list_read', label: 'Read lists' },
  { value: 'report_read', label: 'Read reports' },
];
const POSITIONS = ['Bottom Right', 'Bottom Left', 'Right Middle', 'Top Right'];
const STYLES = ['Icon Only', 'Icon + Label'];

export { AddOnsTab };
export default AddOnsTab;

function DeskAiSettingsPanel() {
  const [response, setResponse] = useState<DeskAiSettingsResponse | null>(null);
  const [draft, setDraft] = useState<DeskAiSettings | null>(null);
  const [agents, setAgents] = useState<
    Array<{ name: string; agent_name?: string }>
  >([]);
  const [status, setStatus] = useState<
    'loading' | 'ready' | 'denied' | 'error'
  >('loading');
  const [loadError, setLoadError] = useState('');
  const [saveError, setSaveError] = useState('');
  const [saving, setSaving] = useState(false);
  const dirty = useMemo(
    () =>
      Boolean(
        response &&
        draft &&
        JSON.stringify(response.settings) !== JSON.stringify(draft),
      ),
    [response, draft],
  );

  const load = async () => {
    setStatus('loading');
    setLoadError('');
    try {
      const [settings, agentResult] = await Promise.all([
        getDeskAiSettings(),
        call
          .get('frappe.client.get_list', {
            doctype: 'Agent',
            fields: JSON.stringify(['name', 'agent_name']),
            limit_page_length: 500,
          })
          .catch(() => null),
      ]);
      setResponse(settings);
      setDraft(settings.settings);
      setAgents(
        (agentResult?.message ?? []) as Array<{
          name: string;
          agent_name?: string;
        }>,
      );
      setStatus('ready');
    } catch (error) {
      setLoadError(getFrappeErrorMessage(error));
      const shape = error as { exc_type?: string; status?: number };
      setStatus(
        shape?.exc_type?.includes('Permission') || shape?.status === 403
          ? 'denied'
          : 'error',
      );
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const update = <K extends keyof DeskAiSettings>(
    key: K,
    value: DeskAiSettings[K],
  ) => {
    setDraft((current) => (current ? { ...current, [key]: value } : current));
    setSaveError('');
  };

  const save = async () => {
    if (!draft || !response || !dirty) return;
    setSaving(true);
    setSaveError('');
    try {
      const saved = await saveDeskAiSettings(draft, response.revision);
      setResponse(saved);
      setDraft(saved.settings);
    } catch (error) {
      const message = getFrappeErrorMessage(error);
      setSaveError(
        /revision|changed|stale/i.test(message)
          ? 'These settings changed elsewhere. Reload the latest values before saving.'
          : message,
      );
    } finally {
      setSaving(false);
    }
  };

  if (status === 'loading')
    return (
      <Card>
        <CardContent className="p-6" role="status">
          Loading DeskAI settings…
        </CardContent>
      </Card>
    );
  if (status === 'denied' || status === 'error')
    return (
      <Card>
        <CardHeader>
          <h3 className="text-[14px] font-semibold text-ink">
            DeskAI settings unavailable
          </h3>
        </CardHeader>
        <CardContent className="space-y-3 pt-0">
          <p role="alert" className="text-sm text-steel">
            {status === 'denied'
              ? 'You need System Manager access to view and change DeskAI settings.'
              : loadError || 'Could not load DeskAI settings.'}
          </p>
          <button
            className="inline-flex min-h-11 items-center gap-2 rounded border px-3"
            onClick={() => void load()}
          >
            <RefreshCw size={15} /> Retry
          </button>
        </CardContent>
      </Card>
    );
  if (!draft || !response) return null;

  const cutoverReady =
    response.cutover_status === 'Suppression Verified' ||
    response.cutover_status === 'Not Required';
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <div className="flex items-start gap-3">
            <Bot className="mt-1 h-5 w-5 text-steel-soft" />
            <div>
              <h3 className="text-[14px] font-semibold text-ink">DeskAI</h3>
              <p className="mt-1 text-[13px] text-steel">
                Configure the assistant launcher and its policy for Frappe Desk.
              </p>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-5 pt-2">
          <DeskAiSwitch
            label="DeskAI"
            description="Allow the assistant launcher in Desk."
            checked={draft.enabled}
            disabled={!cutoverReady && !draft.enabled}
            onChange={(value) => update('enabled', value)}
          />
          <div className="rounded border bg-muted/30 p-3 text-sm" role="status">
            {cutoverReady
              ? `Legacy launcher status: ${response.cutover_status}.`
              : `DeskAI stays disabled until legacy launcher suppression is verified (${response.cutover_status}).`}
          </div>
          <label className="block space-y-1 text-sm font-medium">
            Default assistant
            <select
              className="mt-1 min-h-11 w-full rounded border bg-background px-3"
              value={draft.default_agent ?? ''}
              onChange={(event) =>
                update('default_agent', event.target.value || null)
              }
            >
              <option value="">No default assistant</option>
              {agents.map((agent) => (
                <option key={agent.name} value={agent.name}>
                  {agent.agent_name || agent.name}
                </option>
              ))}
            </select>
          </label>
          <fieldset>
            <legend className="text-sm font-medium">Allowed actions</legend>
            <p className="mb-2 text-xs text-steel">
              Choose what DeskAI may offer. Actual access is still checked for
              each action.
            </p>
            <div className="space-y-2">
              {ACTION_OPTIONS.map((action) => (
                <DeskAiSwitch
                  key={action.value}
                  label={action.label}
                  checked={draft.allowed_actions.includes(action.value)}
                  onChange={(checked) =>
                    update(
                      'allowed_actions',
                      checked
                        ? [...draft.allowed_actions, action.value]
                        : draft.allowed_actions.filter(
                            (item) => item !== action.value,
                          ),
                    )
                  }
                />
              ))}
            </div>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block space-y-1 text-sm font-medium">
              Launcher location
              <select
                className="mt-1 min-h-11 w-full rounded border bg-background px-3"
                value={draft.launcher_position}
                onChange={(event) =>
                  update('launcher_position', event.target.value)
                }
              >
                {POSITIONS.map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
            <label className="block space-y-1 text-sm font-medium">
              Launcher style
              <select
                className="mt-1 min-h-11 w-full rounded border bg-background px-3"
                value={draft.launcher_style}
                onChange={(event) =>
                  update('launcher_style', event.target.value)
                }
              >
                {STYLES.map((value) => (
                  <option key={value}>{value}</option>
                ))}
              </select>
            </label>
          </div>
          <DeskAiSwitch
            label="Live voice"
            description="Voice can only propose actions."
            checked={draft.voice_enabled}
            onChange={(value) => update('voice_enabled', value)}
          />
          {saveError && (
            <div className="rounded border border-destructive/40 p-3">
              <p role="alert" className="text-sm text-destructive">
                {saveError}
              </p>
              <button
                type="button"
                className="min-h-11 underline"
                onClick={() => void load()}
              >
                Discard edits and reload
              </button>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
            <span className="text-sm text-steel" aria-live="polite">
              {saving
                ? 'Saving…'
                : dirty
                  ? 'Unsaved changes'
                  : 'All changes saved'}
            </span>
            <button
              className="min-h-11 rounded bg-primary px-4 text-sm font-semibold text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50"
              disabled={!dirty || saving}
              onClick={() => void save()}
            >
              {saving ? 'Saving…' : 'Save'}
            </button>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardContent className="flex flex-wrap items-center justify-between gap-3 p-4">
          <div>
            <h3 className="text-sm font-semibold">Native Desk settings</h3>
            <p className="text-xs text-steel">
              Open the DeskAI Settings form for system level configuration.
            </p>
          </div>
          <a
            className="inline-flex min-h-11 items-center gap-2 rounded border px-3 text-sm"
            href="/desk/Form/Huf%20DeskAI%20Settings/Huf%20DeskAI%20Settings"
          >
            Open native settings <ExternalLink size={14} />
          </a>
        </CardContent>
      </Card>
    </div>
  );
}

function DeskAiSwitch({
  label,
  description,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  description?: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-4">
      <div>
        <span className="text-sm font-medium">{label}</span>
        {description && <p className="text-xs text-steel">{description}</p>}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className="relative h-6 w-11 shrink-0 rounded-full border bg-muted transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
      >
        <span
          className={`absolute top-0.5 h-4 w-4 rounded-full bg-background transition-transform ${checked ? 'translate-x-5' : 'translate-x-0.5'}`}
        />
      </button>
    </div>
  );
}

function AddOnsTab() {
  return <DeskAiSettingsPanel />;
}
