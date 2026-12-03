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
import { call } from '@/lib/frappe-sdk';
import { usePermissions } from '@/contexts/PermissionsContext';
import { getAgentSettings } from '@/services/agentSettingsApi';
import type { GatewayDoc } from '@/services/gatewayApi';

interface PreFilterSectionProps {
  gateway: GatewayDoc;
  onChange: (patch: Partial<GatewayDoc>) => void;
}

type PreFilterMode = NonNullable<GatewayDoc['pre_filter_mode']>;

/** Decision Runtime pre-filter: classify each inbound message before it reaches the Agent or Flow. */
export function PreFilterSection({ gateway, onChange }: PreFilterSectionProps) {
  const { hasCapability } = usePermissions();
  const canRun = hasCapability('decision.run');
  const [enabled, setEnabled] = useState(false);
  const [policies, setPolicies] = useState<{ name: string; title: string }[]>([]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const settings = await getAgentSettings();
        if (cancelled) return;
        setEnabled(Boolean(settings?.decision_runtime_enabled));
        if (!canRun || !settings?.decision_runtime_enabled) return;
        const response = await call.get('frappe.client.get_list', {
          doctype: 'Decision Policy',
          fields: ['name', 'title'],
          filters: [['disabled', '=', 0]],
          limit_page_length: 999,
        });
        if (cancelled) return;
        setPolicies(
          (response?.message || []).map((p: { name: string; title: string }) => ({
            name: p.name,
            title: p.title,
          }))
        );
      } catch (error) {
        // Not critical: the section simply stays hidden.
        console.error('Failed to load decision settings:', error);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [canRun]);

  if (!enabled || !canRun) return null;

  return (
    <div className="grid gap-3 rounded-lg border p-4">
      <p className="text-sm font-medium">Decision pre-filter</p>
      <p className="text-xs text-muted-foreground">
        Classify each inbound message using a Decision Policy before it reaches the target agent or flow. The
        policy's select question must use option ids "spam" and "no_agent_needed"; any other answer routes
        normally.
      </p>

      <Field label="Pre-filter policy">
        {(fp) => (
          <Select
            value={gateway.pre_filter_policy || '__none'}
            onValueChange={(v) => onChange({ pre_filter_policy: v === '__none' ? '' : v })}
          >
            <SelectTrigger {...fp}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__none">None</SelectItem>
              {policies.map((policy) => (
                <SelectItem key={policy.name} value={policy.name}>
                  {policy.title || policy.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      </Field>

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
