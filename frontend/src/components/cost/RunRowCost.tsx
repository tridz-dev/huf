import { CostSourceNote } from '@/components/cost/CostSourceNote';
import { formatCost } from '@/lib/cost/costLabels';
import { costSourceNote } from '@/lib/cost/costSourceNote';

interface RunRowCostProps {
  status?: string | null;
  cost?: number | null;
  cost_source?: string | null;
  cost_calculation_status?: string | null;
  /** 1 when the run stored a price snapshot; older runs have none. */
  has_pricing_snapshot?: number | boolean | null;
}

/** The cost cell of a run list row: the amount plus a tooltip saying where it came from. */
export function RunRowCost({ run }: { run: RunRowCostProps }) {
  if (run.status === 'Failed' && !run.cost) return <>—</>; // failed before any billable model call
  if (typeof run.cost !== 'number' && !run.cost_source) return <>Not available</>;
  return (
    <span className="inline-flex items-center justify-end gap-1">
      {formatCost(run.cost, run.cost_source, run.cost_calculation_status)}
      <CostSourceNote note={costSourceNote({ source: run.cost_source, hasSnapshot: !!run.has_pricing_snapshot })} variant="tooltip" />
    </span>
  );
}
