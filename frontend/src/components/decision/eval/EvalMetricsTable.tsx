import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { EvalDeploymentMetrics, EvalMetricKey } from '@/services/decision/decisionEvalApi';
import { METRIC_LABELS, caseCounts, describeCounts, formatMetric, metricBasis } from './evalFormat';

const COLUMNS: EvalMetricKey[] = [
  'accuracy',
  'macro_f1',
  'mae',
  'abstain_rate',
  'error_rate',
  'p50_latency_ms',
  'p95_latency_ms',
  'total_cost',
  'cost_per_correct',
];

interface EvalMetricsTableProps {
  metrics: Record<string, EvalDeploymentMetrics>;
}

function CaseBreakdown({ row }: { row: EvalDeploymentMetrics }) {
  const c = caseCounts(row);
  if (c.answered == null) return null;
  return (
    <span className="block font-sans text-meta font-normal text-steel" data-testid="case-breakdown">
      {describeCounts({ answered: c.answered, undecided: c.abstained, errored: c.errored })}
    </span>
  );
}

/** One row per deployment with the contract metrics. Machine values are mono. */
export function EvalMetricsTable({ metrics }: EvalMetricsTableProps) {
  const entries = Object.entries(metrics);
  return (
    <div className="overflow-x-auto rounded border border-line">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Deployment</TableHead>
            <TableHead className="text-right">Cases</TableHead>
            {COLUMNS.map((key) => (
              <TableHead key={key} className="text-right">
                {key === 'accuracy' ? 'Case accuracy' : METRIC_LABELS[key]}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {entries.map(([deployment, row]) => (
            <TableRow key={deployment} data-testid={`metrics-row-${deployment}`}>
              <TableCell className="font-mono text-ui-text">{deployment}</TableCell>
              <TableCell className="text-right font-mono">
                {row.n_cases}
                <CaseBreakdown row={row} />
              </TableCell>
              {COLUMNS.map((key) => {
                const basis = metricBasis(key, row);
                return (
                  <TableCell key={key} className="text-right font-mono">
                    {formatMetric(key, row[key])}
                    {basis && (
                      <span className="block font-sans text-meta font-normal text-steel" data-testid={`basis-${deployment}-${key}`}>
                        {basis}
                      </span>
                    )}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
