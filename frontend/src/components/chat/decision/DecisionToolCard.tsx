import type { ReactNode } from 'react';
import { DecisionTraceChip } from './DecisionTraceChip';
import { decisionTraceFromResult } from '@/services/decision/decisionChat';

/**
 * Tool-card renderer for decide tool results. Returns the trace chip when the result carries a
 * `decision_trace`, or null so other renderers (and the plain tool row) take over.
 */
export function renderDecisionResult(raw: unknown): ReactNode | null {
  const trace = decisionTraceFromResult(raw);
  if (!trace) return null;
  return (
    <div className="flex w-full min-w-0 flex-col">
      <DecisionTraceChip trace={trace} />
    </div>
  );
}
