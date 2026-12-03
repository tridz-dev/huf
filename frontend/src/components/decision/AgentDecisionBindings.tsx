import { useEffect, useState } from 'react';
import { DecisionBindingControl, type AgentDecisionBindingRow } from '@/components/decision/DecisionBindingControl';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { usePermissions } from '@/contexts/PermissionsContext';
import { getBindingStats, type BindingStats } from '@/services/decision/decisionApi';

/** Agent-level decision surfaces, in the order they are shown. */
export const AGENT_DECISION_SURFACES = [
  'Tool Selection',
  'Agent Tool',
  'Skill Selection',
  'Procedure Selection',
  'RAG Filter',
  'Model Routing',
] as const;

/** Agent Routing applies to the Hub Orchestrator only (matches backend HUB_AGENT_NAME). */
const HUB_AGENT_NAME = 'Hub Orchestrator';
const AGENT_ROUTING_SURFACE = 'Agent Routing';

interface AgentDecisionBindingsProps {
  agentName?: string;
  bindings: AgentDecisionBindingRow[];
  onChange: (bindings: AgentDecisionBindingRow[]) => void;
  locked?: boolean;
}

/** Decision policy bindings for one Agent: one control per surface plus last-7-day stats. */
export function AgentDecisionBindings({ agentName, bindings, onChange, locked }: AgentDecisionBindingsProps) {
  const { hasCapability } = usePermissions();
  const [stats, setStats] = useState<Record<string, BindingStats>>({});
  const canUse = hasCapability('decision.run');

  useEffect(() => {
    if (!agentName || !canUse) return;
    let cancelled = false;
    getBindingStats(agentName)
      .then((res) => {
        if (cancelled) return;
        setStats(Object.fromEntries(res.bindings.map((b) => [`${b.surface}:${b.policy}`, b])));
      })
      .catch(() => { if (!cancelled) setStats({}); });
    return () => { cancelled = true; };
  }, [agentName, canUse, bindings.length]);

  if (!canUse) return null;

  const surfaces: readonly string[] = agentName === HUB_AGENT_NAME
    ? [...AGENT_DECISION_SURFACES, AGENT_ROUTING_SURFACE]
    : AGENT_DECISION_SURFACES;

  const update = (surface: string, next: AgentDecisionBindingRow | undefined) => {
    const rest = bindings.filter((b) => b.surface !== surface);
    onChange(next ? [...rest, next] : rest);
  };

  return (
    <div className="space-y-2" data-testid="agent-decision-bindings">
      <RuntimeDisabledBanner />
      <p className="text-ui-text text-steel">Decision policies that shape what this agent sees. Off by default.</p>
      {surfaces.map((surface) => {
        const value = bindings.find((b) => b.surface === surface);
        return (
          <DecisionBindingControl
            key={surface}
            surface={surface}
            value={value}
            stats={value ? stats[`${surface}:${value.policy}`] : undefined}
            onChange={(next) => update(surface, next)}
            disabled={locked}
          />
        );
      })}
    </div>
  );
}
