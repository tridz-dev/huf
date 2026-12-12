import { formatCost } from '@/lib/cost/costLabels';
import { DefinitionRow } from '@/components/executions/RunDetailParts';
import type { DecisionTotals } from '@/services/decision/decisionApi';

/** Decision token and cost rows for the run detail "Tokens & Cost" column. Hidden when the run made no paid decisions. */
export function DecisionCostRows({ run }: { run: DecisionTotals }) {
  if (typeof run.decision_cost !== 'number' || run.decision_cost <= 0) return null;
  return (
    <>
      <DefinitionRow label="Decision input" value={(run.decision_input_tokens ?? 0).toLocaleString()} />
      <DefinitionRow label="Decision output" value={(run.decision_output_tokens ?? 0).toLocaleString()} />
      <DefinitionRow label="Decision cost" value={`$${run.decision_cost.toFixed(6)}`} />
    </>
  );
}

/** Cost cell for the runs table: the run's own cost, with a second line when decisions were made. */
export function RunCostCell({
  cost,
  totals,
  costSource,
  costStatus,
  failedBeforeBilling,
}: {
  cost?: number | null;
  totals: DecisionTotals;
  costSource?: string | null;
  costStatus?: string | null;
  failedBeforeBilling?: boolean;
}) {
  const count = totals.decision_call_count;
  return (
    <div className="flex flex-col items-end gap-1">
      <div className="text-right font-mono text-xs tabular-nums text-steel">
        {failedBeforeBilling
          ? '—' // failed before any billable model call
          : typeof cost === 'number' || costSource
            ? formatCost(cost, costSource, costStatus)
            : 'Not available'}
      </div>
      {typeof count === 'number' && count > 0 && (
        <div className="text-right font-mono text-xs tabular-nums text-steel">
          {count} decision{count !== 1 ? 's' : ''}, ${(totals.decision_cost ?? 0).toFixed(6)}
        </div>
      )}
    </div>
  );
}
