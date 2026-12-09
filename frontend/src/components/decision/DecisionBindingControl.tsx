import { Label } from '@/components/ui/label';
import { useId, useMemo, useState, useEffect } from 'react';
import { Input } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { Combobox } from '@/components/ui/combobox';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { Info } from 'lucide-react';
import { db } from '@/lib/frappe-sdk';
import type { BindingStats } from '@/services/decision/decisionApi';

/**
 * Agent Decision Binding row from child table
 */
export interface AgentDecisionBindingRow {
  name?: string;
  surface: string;
  policy: string;
  mode: 'Off' | 'Shadow' | 'Advise' | 'Enforce';
  latency_budget_ms?: number;
  priority?: number;
  enabled?: 0 | 1;
  /** Agent Tool only: also expose the policy as its own `decide_<policy>` tool. */
  expose_as_tool?: 0 | 1;
}

/**
 * The time limit is an optional override. "No override" is stored as 0 by the Int field (and read
 * back as 0), and the runtime treats 0 like a blank, so 0 is never shown as a value: it is blank.
 * A typed value must be a whole number of milliseconds above 0.
 */
export function parseTimeLimit(text: string): { value: number | undefined; error: string | null } {
  const trimmed = text.trim();
  if (trimmed === '') return { value: undefined, error: null };
  if (!/^\d+$/.test(trimmed) || Number(trimmed) < 1) {
    return { value: undefined, error: 'Enter a whole number of milliseconds above 0, or leave blank to use the default.' };
  }
  return { value: Number(trimmed), error: null };
}

/**
 * Surfaces where Advise mode is available (not offered for other surfaces)
 */
const ADVISE_SURFACES = new Set([
  'Tool Selection',
  'Skill Selection',
  'Procedure Selection',
  'Agent Routing',
  'RAG Filter',
]);

/**
 * Mode help text (plain language explanation)
 */
const MODE_HELP: Record<string, string> = {
  Off: 'Off. This binding does nothing.',
  Shadow: 'Runs in the background and is only logged. The Agent never sees the answer. Use it to try a policy before turning it on.',
  Advise: 'The Agent sees a labelled suggestion with scores and still chooses freely. Nothing is narrowed.',
  Enforce: 'The result is applied and the Agent follows it. If the policy times out or fails, the Agent carries on as usual.',
};

/** Mode help that differs on the Agent Tool surface, where the answer is always returned to the Agent as advice. */
const AGENT_TOOL_MODE_HELP: Record<string, string> = {
  Off: MODE_HELP.Off,
  Shadow: 'The Agent can call the tool, but the answer is only logged and the Agent gets no result. Use to test a policy first.',
  Enforce: 'The Agent gets the policy answer when it calls the tool and may use it or ignore it. There is no separate Advise mode: the tool itself is the advice.',
};

/**
 * Surface help text (what the surface decides)
 */
const SURFACE_HELP: Record<string, string> = {
  'Tool Selection': 'Decides which tools to show the Agent.',
  'Skill Selection': 'Decides which skills to make available.',
  'Procedure Selection': 'Decides which procedures to expose.',
  'Model Routing': 'Decides which model to use for this conversation.',
  'Agent Routing': 'Decides which Agent to route to (Hub Orchestrator only).',
  'RAG Filter': 'Decides which knowledge to include in context.',
  'Context Relevance': 'Decides which conversation history is relevant.',
  'Input Guardrail': 'Judges input before processing.',
  'Output Guardrail': 'Judges output before sending to user.',
  'Output Verification': 'Verifies output quality.',
  'Agent Tool': 'Lets the Agent ask this policy a question through the `decide` tool. The Agent decides what to do with the answer.',
};

interface DecisionBindingControlProps {
  /**
   * Surface name this control manages
   */
  surface: string;
  /**
   * Current binding row for this surface, undefined if not set
   */
  value: AgentDecisionBindingRow | undefined;
  /**
   * Called when binding changes (including deletions)
   */
  onChange: (value: AgentDecisionBindingRow | undefined) => void;
  /**
   * Stats for this binding (read-only display)
   */
  stats?: BindingStats;
  /**
   * Hide this control (site switch off or user lacks decision.run)
   */
  disabled?: boolean;
  /** Agent Tool only: this is the empty row for adding one more policy. */
  addAnother?: boolean;
}

export function DecisionBindingControl({
  surface,
  value,
  onChange,
  stats,
  disabled = false,
  addAnother = false,
}: DecisionBindingControlProps) {
  const modeGroupId = useId();
  const [policyOptions, setPolicyOptions] = useState<Array<{ value: string; label: string }>>([]);

  // Load available policies on mount
  useEffect(() => {
    db.getDocList('Decision Policy', {
      fields: ['name'],
      limit: 500,
    })
      .then((policies: Array<{ name: string }>) => {
        setPolicyOptions(
          policies.map((p) => ({
            value: p.name,
            label: p.name,
          }))
        );
      })
      .catch((error: Error) => {
        console.error('Error loading policies:', error);
      });
  }, []);

  const isAdviseApplicable = ADVISE_SURFACES.has(surface);
  const modeOptions = isAdviseApplicable
    ? ['Off', 'Shadow', 'Advise', 'Enforce']
    : ['Off', 'Shadow', 'Enforce'];

  // Time limit: 0 means "use the surface default", shown as blank; invalid text is kept visible with an error.
  const savedLimit = value?.latency_budget_ms ? value.latency_budget_ms : undefined;
  const [limitDraft, setLimitDraft] = useState(savedLimit ? String(savedLimit) : '');
  useEffect(() => {
    setLimitDraft((prev) => {
      const parsed = parseTimeLimit(prev);
      if (parsed.error) return prev;
      return parsed.value === savedLimit ? prev : savedLimit ? String(savedLimit) : '';
    });
  }, [savedLimit]);
  const limitError = parseTimeLimit(limitDraft).error;

  // Format stats summary: "212 calls, followed advice 78%, fallback 2%, $0.01"
  const statsSummary = useMemo(() => {
    if (!stats) return null;
    const parts: string[] = [];
    if (stats.stats.calls > 0) {
      parts.push(`${stats.stats.calls} calls`);
    }
    if (value?.mode === 'Advise' && stats.stats.advise_followed_rate !== null) {
      parts.push(`followed advice ${Math.round(stats.stats.advise_followed_rate * 100)}%`);
    }
    if (value?.mode === 'Shadow' && stats.stats.shadow_agreement !== null) {
      parts.push(`agreement ${Math.round(stats.stats.shadow_agreement * 100)}%`);
    }
    if (stats.stats.fallback_rate > 0) {
      parts.push(`fallback ${Math.round(stats.stats.fallback_rate * 100)}%`);
    }
    return parts.length > 0 ? parts.join(', ') : null;
  }, [stats, value?.mode]);

  if (disabled) {
    return null;
  }
  const modeHelp = surface === 'Agent Tool' ? AGENT_TOOL_MODE_HELP : MODE_HELP;

  const handleModeChange = (newMode: string) => {
    if (!value) {
      // Create new binding with Off mode
      onChange({
        surface,
        policy: '',
        mode: newMode as 'Off' | 'Shadow' | 'Advise' | 'Enforce',
        enabled: 1,
      });
    } else {
      onChange({
        ...value,
        mode: newMode as 'Off' | 'Shadow' | 'Advise' | 'Enforce',
      });
    }
  };

  const handlePolicyChange = (policy: string) => {
    if (policy === '') {
      // Delete the binding
      onChange(undefined);
    } else {
      onChange({
        ...(value || { surface, mode: 'Off' as const, enabled: 1 }),
        policy,
      });
    }
  };

  const handleLatencyChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setLimitDraft(e.target.value);
    const latency = parseTimeLimit(e.target.value).value;
    if (!value) {
      onChange({
        surface,
        policy: '',
        mode: 'Off',
        latency_budget_ms: latency,
        enabled: 1,
      });
    } else {
      onChange({
        ...value,
        latency_budget_ms: latency,
      });
    }
  };

  return (
    <div className="space-y-3 border-t pt-3">
      <div className="flex items-center justify-between">
        <h4 className="font-medium text-sm">{addAnother ? `${surface} (add another policy)` : surface}</h4>
        {stats && statsSummary && (
          <TooltipProvider>
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="text-xs text-muted-foreground cursor-help flex items-center gap-1">
                  Last 7 days: {statsSummary}
                  <Info className="w-3 h-3" />
                </span>
              </TooltipTrigger>
              <TooltipContent>
                <p className="text-xs">Statistics are for information only.</p>
              </TooltipContent>
            </Tooltip>
          </TooltipProvider>
        )}
      </div>

      <div className="space-y-2 pl-0">
        <div className="grid gap-2">
          <Label className="text-sm font-medium">Policy for {surface}</Label>
          <Combobox
            options={policyOptions}
            value={value?.policy || ''}
            onValueChange={handlePolicyChange}
            placeholder="Select a policy..."
            searchPlaceholder="Search policies..."
            emptyText="No policies yet. Create one under Decision Policies, then come back."
          />
          <p className="text-xs text-muted-foreground">
            {SURFACE_HELP[surface] || 'Decides on this surface.'}
          </p>
        </div>

        <div className="grid gap-2">
          <Label className="text-sm font-medium" id={`${modeGroupId}-label`}>Mode</Label>
          <div className="flex gap-2" role="group" aria-labelledby={`${modeGroupId}-label`}>
            {modeOptions.map((mode) => (
              <TooltipProvider key={mode}>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      type="button"
                      aria-pressed={value?.mode === mode}
                      onClick={() => handleModeChange(mode)}
                      className={`px-3 py-1 rounded text-sm font-medium transition-colors ${
                        value?.mode === mode
                          ? 'bg-primary text-primary-foreground'
                          : 'bg-muted text-muted-foreground hover:bg-muted/80'
                      }`}
                    >
                      {mode}
                    </button>
                  </TooltipTrigger>
                  <TooltipContent>
                    <p className="max-w-xs">{modeHelp[mode]}</p>
                  </TooltipContent>
                </Tooltip>
              </TooltipProvider>
            ))}
          </div>
          {value?.mode && modeHelp[value.mode] && (
            <p className="text-xs text-muted-foreground italic">
              {modeHelp[value.mode]}
            </p>
          )}
        </div>

        {surface === 'Agent Tool' && value?.policy && (
          <div className="flex items-center justify-between gap-3">
            <div>
              <Label className="text-sm font-medium">Also expose as its own tool</Label>
              <p className="text-xs text-muted-foreground">
                Adds a tool named for this policy so the Agent does not have to pick it by name.
              </p>
            </div>
            <Switch
              checked={value.expose_as_tool === 1}
              onCheckedChange={(checked) => onChange({ ...value, expose_as_tool: checked ? 1 : 0 })}
              aria-label="Expose as its own tool"
            />
          </div>
        )}

        {value && value.mode !== 'Off' && (
          <div className="grid gap-2">
            <Label htmlFor={`${modeGroupId}-latency`} className="text-sm font-medium">
              Time limit (ms)
              <span className="font-normal text-muted-foreground ml-1">(optional override)</span>
            </Label>
            <Input
              id={`${modeGroupId}-latency`}
              type="number"
              value={limitDraft}
              onChange={handleLatencyChange}
              placeholder="Default"
              min="1"
              step="1"
              aria-invalid={limitError ? true : undefined}
              aria-describedby={`${modeGroupId}-latency-help`}
              className="w-full"
            />
            <p
              id={`${modeGroupId}-latency-help`}
              className={limitError ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'}
              role={limitError ? 'alert' : undefined}
            >
              {limitError ??
                'Leave blank to use the default for this surface. If the policy takes longer, the Agent carries on as usual.'}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
