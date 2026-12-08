import { peelToolResult } from '@/components/chat/flow-builder-cards/envelope';
import type { DecisionTrace } from '@/types/decision.types';

/** Tool-result key that carries the decision trace (contract 2.5). */
export const DECISION_TRACE_KEY = 'decision_trace';

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

const OUTCOMES: DecisionTrace['outcome'][] = ['answered', 'abstained', 'error', 'blocked'];

/** Structural check: a trace must carry the identity and outcome fields the chip renders. */
export function isDecisionTrace(value: unknown): value is DecisionTrace {
  if (!isObj(value)) return false;
  return (
    typeof value.decision_call === 'string' &&
    value.decision_call.length > 0 &&
    typeof value.policy === 'string' &&
    typeof value.outcome === 'string' &&
    (OUTCOMES as string[]).includes(value.outcome)
  );
}

/**
 * Reads the trace from a decide tool result (object, JSON string, or socket wrapper).
 * Returns null when the result carries no trace, so callers render no chip.
 */
export function decisionTraceFromResult(raw: unknown): DecisionTrace | null {
  const peeled = peelToolResult(raw);
  if (!isObj(peeled)) return null;
  const trace = peeled[DECISION_TRACE_KEY];
  return isDecisionTrace(trace) ? trace : null;
}

/** Name heuristic for the decide tool (contract L4). Result-key detection is the primary path. */
export function isDecisionToolName(name: string | undefined): boolean {
  return !!name && /decid/i.test(name);
}

/** Link target for the decision call record. */
export function decisionCallPath(decisionCall: string): string {
  return `/executions/decisions/${encodeURIComponent(decisionCall)}`;
}

/** Human label for the answer part of the chip: the first answer value, or the outcome when there is none. */
export function decisionAnswerLabel(trace: DecisionTrace): string {
  const first = Array.isArray(trace.answers) ? trace.answers[0] : undefined;
  if (trace.outcome === 'answered' && first && first.value !== undefined && first.value !== null && first.value !== '') {
    return typeof first.value === 'string' ? first.value : JSON.stringify(first.value);
  }
  return OUTCOME_LABEL[trace.outcome];
}

export const OUTCOME_LABEL: Record<DecisionTrace['outcome'], string> = {
  answered: 'Answered',
  abstained: 'Abstained',
  blocked: 'Blocked',
  error: 'Error',
};

/** Latency as a compact machine value, e.g. `84 ms` or `1.2 s`. */
export function formatDecisionLatency(ms: number): string {
  if (!Number.isFinite(ms) || ms < 0) return '';
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}
