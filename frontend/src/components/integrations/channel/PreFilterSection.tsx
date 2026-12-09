import { useEffect, useState } from 'react';
import { Field } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { Button } from '@/components/ui/button';
import { PolicyPicker } from '@/components/flow/forms/decision/PolicyPicker';
import { usePermissions } from '@/contexts/PermissionsContext';
import { getAgentSettings } from '@/services/agentSettingsApi';
import type { GatewayDoc } from '@/services/gatewayApi';

interface PreFilterSectionProps {
  gateway: GatewayDoc;
  onChange: (patch: Partial<GatewayDoc>) => void;
}

type PreFilterMode = NonNullable<GatewayDoc['pre_filter_mode']>;

const MODE_HELP: Record<string, string> = {
  Off: 'Off: the policy is not run. Messages go straight to the target.',
  Shadow: 'Shadow: the policy runs and is logged, but every message still reaches the target. Use it to check results first.',
  Enforce: 'Enforce: messages classified as spam are dropped and "no agent needed" messages get the reply below. Other messages route normally.',
};

/** Decision Runtime pre-filter: classify each inbound message before it reaches the Agent or Flow. */
export function PreFilterSection({ gateway, onChange }: PreFilterSectionProps) {
  const { hasCapability } = usePermissions();
  const canRun = hasCapability('decision.run');
  const [enabled, setEnabled] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const settings = await getAgentSettings();
        if (cancelled) return;
        setEnabled(Boolean(settings?.decision_runtime_enabled));
      } catch (error) {
        // Not critical: the section simply stays hidden.
        console.error('Failed to load decision settings:', error);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (!enabled || !canRun) return null;

  return (
    <div className="grid gap-3 rounded-lg border p-4">
      <p className="text-sm font-medium">Decision pre-filter</p>
      <p className="text-xs text-muted-foreground">
        Classify each inbound message using a Decision Policy before it reaches the target agent or flow. The
        policy's select question must use option ids "spam" and "no_agent_needed"; any other answer routes
        normally.
      </p>

      <PolicyPicker
        id="gateway-pre-filter-policy"
        value={gateway.pre_filter_policy || ''}
        onChange={(v) =>
          onChange({
            pre_filter_policy: v,
            // A policy with mode Off does nothing; start in Shadow so the effect is observable but harmless.
            ...(!gateway.pre_filter_mode || gateway.pre_filter_mode === 'Off' ? { pre_filter_mode: 'Shadow' as PreFilterMode } : {}),
          })
        }
      />
      {gateway.pre_filter_policy && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="justify-self-start"
          onClick={() => onChange({ pre_filter_policy: '', pre_filter_mode: 'Off' })}
        >
          Remove pre-filter
        </Button>
      )}

      {gateway.pre_filter_policy && (
        <Field label="Pre-filter mode">
          {(fp) => (
            <Select
              value={gateway.pre_filter_mode || 'Off'}
              onValueChange={(v) => onChange({ pre_filter_mode: v as PreFilterMode })}
            >
              <SelectTrigger {...fp}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="Off">Off</SelectItem>
                <SelectItem value="Shadow">Shadow (review only)</SelectItem>
                <SelectItem value="Enforce">Enforce</SelectItem>
              </SelectContent>
            </Select>
          )}
        </Field>
      )}
      {gateway.pre_filter_policy && (
        <p className="text-xs text-muted-foreground" data-testid="pre-filter-mode-help">
          {MODE_HELP[gateway.pre_filter_mode || 'Off']}
        </p>
      )}

      {gateway.pre_filter_policy && gateway.pre_filter_mode === 'Enforce' && (
        <Field label={'"No agent needed" reply'}>
          {(fp) => (
            <Input
              {...fp}
              value={gateway.pre_filter_no_agent_reply || ''}
              onChange={(e) => onChange({ pre_filter_no_agent_reply: e.target.value })}
              placeholder="e.g. Thanks for reaching out. We'll get back to you soon."
            />
          )}
        </Field>
      )}
    </div>
  );
}
