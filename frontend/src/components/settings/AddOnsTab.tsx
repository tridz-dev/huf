import { useEffect, useId, useMemo, useState } from 'react';
import { Bot, ExternalLink, RefreshCw } from 'lucide-react';
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { Label } from '@/components/ui/label';
import { Switch } from '@/components/ui/switch';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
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

type ActionGroup = 'read' | 'draft' | 'publish';

const ACTION_OPTIONS: Array<{
  value: string;
  label: string;
  group: ActionGroup;
  description?: string;
}> = [
  { value: 'navigate', label: 'Open Desk routes', group: 'read' },
  { value: 'record_read', label: 'Read records', group: 'read' },
  { value: 'list_read', label: 'Read lists', group: 'read' },
  { value: 'report_read', label: 'Read reports', group: 'read' },
  {
    value: 'studio_draft_text',
    label: 'Edit Studio draft text',
    group: 'draft',
    description: 'Propose changes to draft pages only. Nothing goes live.',
  },
  {
    value: 'studio_publish_page',
    label: 'Publish Studio page',
    group: 'publish',
    description:
      'Make a draft page live after a separate confirmation. Allow this separately from draft editing.',
  },
  {
    value: 'studio_restore_page',
    label: 'Restore previous Studio revision',
    group: 'publish',
    description:
      'Republish the revision that was live before a publish that could not be verified. Allow this separately from publishing.',
  },
  {
    value: 'desk_page_register',
    label: 'Register Desk page',
    group: 'publish',
    description:
      'Expose an installed Frappe UI island as a Desk page. Needs developer mode and the Administrator account.',
  },
  {
    value: 'web_page_create',
    label: 'Create Web Page from a template',
    group: 'publish',
    description:
      'Fill a Web Template with plain text values. You choose published or unpublished in the review.',
  },
  {
    value: 'report_builder_save',
    label: 'Save Report Builder report',
    group: 'publish',
    description:
      'Save fields, filters and order for a Report Builder report. Query and script reports are never changed.',
  },
  {
    value: 'studio_app_draft_create',
    label: 'Create a Studio draft',
    group: 'publish',
    description: 'Allow the Administrator to review and create unpublished Studio pages.',
  },
  {
    value: 'app_blueprint_create',
    label: 'Create a Desk app',
    group: 'publish',
    description:
      'Let the Administrator review and create custom forms, list views, reports and a workspace together.',
  },
];
const ACTION_GROUPS: Array<{ id: ActionGroup; title: string; hint?: string }> = [
  { id: 'read', title: 'Read' },
  { id: 'draft', title: 'Draft changes' },
  {
    id: 'publish',
    title: 'Publish and create',
    hint: 'Each of these changes the site only after its own on-screen confirmation. Allow them one at a time.',
  },
];
const NO_ASSISTANT = '__deskai_no_agent__';
const POSITIONS = ['Bottom Right', 'Bottom Left', 'Right Middle', 'Top Right'];
const STYLES = ['Icon Only', 'Icon + Label'];
// User-visible approval mode words live here only; the stored values stay ask / auto / full.
const APPROVAL_MODES = [
  { value: 'ask', label: 'Ask every time', description: 'Every change shows an approval card.' },
  {
    value: 'auto',
    label: 'Auto-apply drafts',
    description: 'Reversible changes (drafts, edits) apply automatically. Everything else still asks.',
  },
  {
    value: 'full',
    label: 'Auto-apply drafts and publishing',
    description:
      'Reversible and risky changes (including publishing) apply automatically. Destructive ones still ask.',
  },
] as const;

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
          <DeskAiSelect
            label="Default assistant"
            options={[
              { value: NO_ASSISTANT, label: 'No default assistant' },
              ...agents.map((agent) => ({
                value: agent.name,
                label: agent.agent_name || agent.name,
              })),
            ]}
            value={draft.default_agent ?? NO_ASSISTANT}
            onChange={(value) =>
              update('default_agent', value === NO_ASSISTANT ? null : value)
            }
          />
          <fieldset>
            <legend className="text-sm font-medium">Allowed actions</legend>
            <p className="mb-2 text-xs text-steel">
              Choose what DeskAI may offer. Actual access is still checked for
              each action.
            </p>
            {ACTION_GROUPS.map((group) => (
              <div
                key={group.id}
                role="group"
                aria-label={group.title}
                className="mb-3 space-y-2"
              >
                <h4 className="text-xs font-semibold uppercase tracking-wide text-steel">
                  {group.title}
                </h4>
                {group.hint && (
                  <p className="text-xs text-steel">{group.hint}</p>
                )}
                {ACTION_OPTIONS.filter(
                  (action) => action.group === group.id,
                ).map((action) => (
                  <DeskAiSwitch
                    key={action.value}
                    label={action.label}
                    description={action.description}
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
            ))}
          </fieldset>
          <fieldset>
            <legend className="text-sm font-medium">Approval mode limit</legend>
            <p className="mb-2 text-xs text-steel">
              Each user picks an approval mode per chat, up to this limit. Voice
              always asks.
            </p>
            <RadioGroup
              aria-label="Approval mode limit"
              value={draft.max_approval_mode ?? 'ask'}
              onValueChange={(value) =>
                update('max_approval_mode', value as 'ask' | 'auto' | 'full')
              }
            >
              {APPROVAL_MODES.map((mode) => (
                <div
                  key={mode.value}
                  className="flex min-h-11 items-start gap-3"
                >
                  <RadioGroupItem
                    id={`deskai-mode-${mode.value}`}
                    value={mode.value}
                    className="mt-0.5"
                  />
                  <Label
                    htmlFor={`deskai-mode-${mode.value}`}
                    className="cursor-pointer leading-normal"
                  >
                    <span className="text-sm font-medium">{mode.label}</span>
                    <span className="block text-xs text-steel">
                      {mode.description}
                    </span>
                  </Label>
                </div>
              ))}
            </RadioGroup>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-2">
            <DeskAiSelect
              label="Launcher location"
              options={POSITIONS.map((value) => ({ value, label: value }))}
              value={draft.launcher_position}
              onChange={(value) => update('launcher_position', value)}
            />
            <DeskAiSelect
              label="Launcher style"
              options={STYLES.map((value) => ({ value, label: value }))}
              value={draft.launcher_style}
              onChange={(value) => update('launcher_style', value)}
            />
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
      <Switch
        aria-label={label}
        checked={checked}
        disabled={disabled}
        onCheckedChange={onChange}
      />
    </div>
  );
}

function DeskAiSelect({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: Array<{ value: string; label: string }>;
  value: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger className="min-h-11 w-full" id={id}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

function AddOnsTab() {
  return <DeskAiSettingsPanel />;
}
