import { Progress } from '@/components/ui/progress';
import type { EvalCalibration } from '@/services/decision/decisionEvalApi';
import { formatNumber, formatPercent } from './evalFormat';
import './evalMetricTypes';

interface CalibrationChartProps {
  calibration: EvalCalibration;
}

/**
 * Reliability view: for each confidence band, how often the deployment was right.
 * A well-calibrated deployment has the accuracy bar level with the confidence bar.
 */
export function CalibrationChart({ calibration }: CalibrationChartProps) {
  const bins = calibration.bins.filter((bin) => bin.count > 0);
  if (bins.length === 0) {
    const left = calibration.n_undecided_excluded;
    return (
      <p className="text-ui-text text-steel" data-testid="calibration-empty">
        No answered cases, so calibration is not available
        {left ? <> ({left} undecided left out)</> : null}.
      </p>
    );
  }
  const points = calibration.n_points ?? bins.reduce((sum, bin) => sum + bin.count, 0);
  return (
    <div className="space-y-3">
      <p className="text-ui-text text-steel">
        Based on <span className="font-mono text-ink">{points}</span> answered question {points === 1 ? 'answer' : 'answers'}
        {calibration.n_cases !== undefined && (
          <>
            {' '}from <span className="font-mono text-ink">{calibration.n_cases}</span> {calibration.n_cases === 1 ? 'case' : 'cases'}
          </>
        )}
        . Unanswered, errored and undecided answers are not in it.{calibration.n_undecided_excluded ? <> <span className="font-mono text-ink">{calibration.n_undecided_excluded}</span> undecided left out.</> : null} Expected calibration error <span className="font-mono text-ink">{formatNumber(calibration.ece)}</span> · Brier score{' '}
        <span className="font-mono text-ink">{formatNumber(calibration.brier)}</span>
      </p>
      <ul className="space-y-2" aria-label="Calibration by confidence band">
        {bins.map((bin) => (
          <li key={bin.lo} className="grid grid-cols-[6rem_1fr_9rem] items-center gap-3 text-meta">
            <span className="font-mono text-steel">
              {formatPercent(bin.lo, 0)}–{formatPercent(bin.hi, 0)}
            </span>
            <span className="space-y-1">
              <Progress value={(bin.mean_conf ?? 0) * 100} className="h-1.5 bg-paper-deep [&>div]:bg-steel-soft" aria-label={`Mean confidence ${formatPercent(bin.mean_conf, 0)}`} />
              <Progress value={(bin.accuracy ?? 0) * 100} className="h-1.5 bg-paper-deep [&>div]:bg-signal" aria-label={`Accuracy ${formatPercent(bin.accuracy, 0)}`} />
            </span>
            <span className="text-right font-mono text-steel">
              {bin.accuracy === null ? '–' : Math.round(bin.accuracy * bin.count)} of {bin.count} right ({formatPercent(bin.accuracy, 0)})
            </span>
          </li>
        ))}
      </ul>
      <p className="flex items-center gap-4 text-meta text-steel">
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className="h-1.5 w-3 rounded-full bg-steel-soft" /> Mean confidence
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className="h-1.5 w-3 rounded-full bg-signal" /> Accuracy
        </span>
      </p>
    </div>
  );
}
