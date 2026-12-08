export interface DecisionAnswer {
  status?: string;
  current_node_id?: string | null;
}

/**
 * True when the server's answer to an approve / reject shows the run moved on: it left "Waiting Approval",
 * or it is waiting at a later approval step. A success toast is only shown for such an answer; an answer
 * that still shows the run waiting at the step that was decided means the decision was not recorded.
 */
export function decisionMovedRun(answer: DecisionAnswer | null | undefined, stepDecided: string | null | undefined): boolean {
  if (!answer || !answer.status) return false;
  if (answer.status !== 'Waiting Approval') return true;
  return !!stepDecided && !!answer.current_node_id && answer.current_node_id !== stepDecided;
}

/** Per-step decision trace the policy router writes into its step output. */
export interface StepDecisionTrace {
  policy: string;
  outcome: 'answered' | 'abstained';
  answers: Array<{ question: string; value: unknown; confidence: number | null }>;
  next_node_id: string | null;
  reason: string;
  latency_ms: number | null;
  error_code: string | null;
}

/** The decision trace of a step output, or null when the step did not run a policy. */
export function traceFromOutput(output: unknown): StepDecisionTrace | null {
  const t = output && typeof output === 'object' ? (output as { decision_trace?: unknown }).decision_trace : null;
  if (!t || typeof t !== 'object') return null;
  const x = t as Partial<StepDecisionTrace>;
  if (typeof x.policy !== 'string') return null;
  return {
    policy: x.policy,
    outcome: x.outcome === 'answered' ? 'answered' : 'abstained',
    answers: Array.isArray(x.answers) ? x.answers : [],
    next_node_id: typeof x.next_node_id === 'string' ? x.next_node_id : null,
    reason: typeof x.reason === 'string' ? x.reason : '',
    latency_ms: typeof x.latency_ms === 'number' ? x.latency_ms : null,
    error_code: typeof x.error_code === 'string' ? x.error_code : null,
  };
}
