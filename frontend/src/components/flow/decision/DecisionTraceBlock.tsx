import { cn } from '@/lib/utils';
import { answerNotes, describeDecisionErrorCode, formatLatency, presentAnswer } from '@/components/decision/DecisionResultPanel';
import { traceFromOutput, type StepDecisionTrace } from '@/lib/flow-run/flowRunDecision';

const OUTCOME: Record<StepDecisionTrace['outcome'], { label: string; cls: string }> = {
  answered: { label: 'Answered', cls: 'bg-good/10 text-good' },
  abstained: { label: 'Unsure', cls: 'bg-muted text-muted-foreground' },
};

/** What the policy decided at one router step: policy, answers with confidence, the path taken and why. */
export function DecisionTraceBlock({ output, titleOf }: { output: unknown; titleOf?: (id: string) => string | null }) {
  const t = traceFromOutput(output);
  if (!t) return null;
  const o = OUTCOME[t.outcome];
  const next = t.next_node_id ? (titleOf?.(t.next_node_id) ?? t.next_node_id) : null;
  return (
    <div className="space-y-1 rounded-md border border-border p-2 text-xs" data-testid="flow-run-decision-trace">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">Policy {t.policy}</span>
        <span className={cn('rounded-full px-2 py-0.5', o.cls)} data-testid="flow-run-decision-outcome">{o.label}</span>
        {t.latency_ms != null ? <span className="text-muted-foreground">{formatLatency(t.latency_ms)}</span> : null}
      </div>
      {t.answers.map((a) => (
        <p key={a.question} data-testid={`flow-run-decision-answer-${a.question}`}>
          {a.question}: <span className="font-medium">{presentAnswer(a).label}</span>
          <span className="text-muted-foreground"> ({answerNotes(a)})</span>
        </p>
      ))}
      {next ? <p>Went to <span className="font-medium">{next}</span></p> : null}
      <p className="text-muted-foreground" data-testid="flow-run-decision-reason">Why: {t.outcome === 'abstained' && t.error_code ? describeDecisionErrorCode(t.error_code) : plainReason(t.reason)}</p>
    </div>
  );
}

function plainReason(reason: string): string {
  if (reason === 'decision_selected') return 'The policy picked the path.';
  if (reason === 'decision_missing_answer') return 'The policy gave no answer for this step.';
  if (reason === 'decision_low_confidence') return 'The answer was below the minimum confidence.';
  if (reason === 'decision_invalid_route') return 'The answer does not match any path from this step.';
  if (reason === 'decision_failed') return 'The decision could not be made.';
  return reason ? reason.replace(/_/g, ' ') : 'The policy chose not to answer.';
}
