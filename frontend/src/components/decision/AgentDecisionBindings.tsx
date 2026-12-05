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
  'Context Relevance',
  'Input Guardrail',
  'Output Guardrail',
  'Output Verification',
] as const;

/** Agent Routing applies to the Hub Orchestrator only (matches backend HUB_AGENT_NAME). */
const HUB_AGENT_NAME = 'Hub Orchestrator';
const AGENT_ROUTING_SURFACE = 'Agent Routing';
const AGENT_TOOL_SURFACE = 'Agent Tool';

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

  const updateAgentTool = (index: number | null, next: AgentDecisionBindingRow | undefined) => {
    const others = bindings.filter((b) => b.surface !== AGENT_TOOL_SURFACE);
    const rows = bindings.filter((b) => b.surface === AGENT_TOOL_SURFACE);
    if (index === null) {
      if (next) rows.push(next);
    } else if (next) {
      rows[index] = next;
    } else {
      rows.splice(index, 1);
    }
    onChange([...others, ...rows]);
  };

  const update = (surface: string, next: AgentDecisionBindingRow | undefined) => {
    const rest = bindings.filter((b) => b.surface !== surface);
    onChange(next ? [...rest, next] : rest);
  };

  return (
    <div className="space-y-2" data-testid="agent-decision-bindings">
      <RuntimeDisabledBanner />
      <p className="text-ui-text text-steel">Each place below stays off until you pick a policy and set its mode. Start with Shadow to try a policy without changing what the Agent does.</p>
      {surfaces.map((surface) => {
        if (surface === AGENT_TOOL_SURFACE) {
          // The decide tool can be bound to several policies: one row each, plus an empty row to add one.
          const rows = bindings.filter((b) => b.surface === AGENT_TOOL_SURFACE);
          return (
            <div key={surface} data-testid="agent-tool-bindings">
              {rows.map((row, index) => (
                <DecisionBindingControl
                  key={row.name ?? `${row.policy}-${index}`}
                  surface={surface}
                  value={row}
                  stats={stats[`${surface}:${row.policy}`]}
                  onChange={(next) => updateAgentTool(index, next)}
                  disabled={locked}
                />
              ))}
              <DecisionBindingControl
                key={`${surface}-new-${rows.length}`}
                surface={surface}
                value={undefined}
                onChange={(next) => updateAgentTool(null, next)}
                disabled={locked}
                addAnother={rows.length > 0}
              />
            </div>
          );
        }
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
