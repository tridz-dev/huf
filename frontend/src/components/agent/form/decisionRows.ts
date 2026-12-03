import type { AgentDecisionBindingRow } from '@/components/decision/DecisionBindingControl';
import { normalizeFlag } from './agentFormModel';

export function decisionRows(rows: AgentDecisionBindingRow[]) {
  return rows.map((b) => ({
    ...(b.name ? { name: b.name } : {}),
    surface: b.surface,
    policy: b.policy,
    mode: b.mode,
    latency_budget_ms: b.latency_budget_ms,
    priority: b.priority ?? 100,
    enabled: normalizeFlag(b.enabled ?? 1),
  }));
}

export function toDecisionRows(items: Array<Partial<AgentDecisionBindingRow>> | undefined): AgentDecisionBindingRow[] {
  return (items || []).map((item) => ({
    name: item.name,
    surface: item.surface as string,
    policy: item.policy as string,
    mode: item.mode || 'Off',
    latency_budget_ms: item.latency_budget_ms,
    priority: item.priority,
    enabled: item.enabled === 0 ? 0 : 1,
  })) as AgentDecisionBindingRow[];
}
