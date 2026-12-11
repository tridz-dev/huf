import { Link } from 'react-router-dom';
import { Link2Icon } from 'lucide-react';
import { ToneDot, type Tone } from '@/components/patterns/tones';
import type { DecisionTrace } from '@/types/decision.types';
import { decisionAnswerLabel, decisionCallPath, formatDecisionLatency } from '@/services/decision/decisionChat';

export interface DecisionTraceChipProps {
  trace: DecisionTrace;
}

/** Outcome to status tone (DESIGN.md decision mapping, contract section 6). */
export const OUTCOME_TONE: Record<DecisionTrace['outcome'], Tone> = {
  answered: 'ready',
  abstained: 'neutral',
  blocked: 'attention',
  error: 'error',
};

/**
 * Sentence-case pill `Decided · <policy> · <answer>` for a decision made inside a chat turn.
 * Renders from the trace object only and links to the decision call record.
 */
export function DecisionTraceChip({ trace }: DecisionTraceChipProps) {
  const latency = formatDecisionLatency(trace.latency_ms);
  const answer = decisionAnswerLabel(trace);
  const label = `Decided ${trace.policy}: ${answer}`;
  const callName = trace.decision_call;
  const content = (
    <>
      <ToneDot tone={OUTCOME_TONE[trace.outcome]} />
      <span className="shrink-0 text-steel">Decided</span>
      <span aria-hidden="true" className="shrink-0 text-steel">·</span>
      <span className="min-w-0 truncate" title={trace.policy}>{trace.policy}</span>
      <span aria-hidden="true" className="shrink-0 text-steel">·</span>
      <span className="shrink-0">{answer}</span>
      {latency ? <span className="shrink-0 font-mono text-steel">{latency}</span> : null}
      <Link2Icon aria-hidden="true" className="h-3 w-3 shrink-0 text-steel" />
    </>
  );
  if (!callName) {
    return (
      <span aria-label={label} data-testid="decision-trace-chip" data-outcome={trace.outcome} className="inline-flex max-w-full min-w-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-line bg-paper px-2.5 py-0.5 text-xs text-ink hover:bg-steel-soft/20">
        {content}
      </span>
    );
  }
  return (
    <Link
      to={decisionCallPath(callName)}
      aria-label={`${label}, open decision ${callName}`}
      data-testid="decision-trace-chip"
      data-outcome={trace.outcome}
      className="inline-flex max-w-full min-w-0 items-center gap-1.5 whitespace-nowrap rounded-full border border-line bg-paper px-2.5 py-0.5 text-xs text-ink hover:bg-steel-soft/20"
    >
      {content}
    </Link>
  );
}
