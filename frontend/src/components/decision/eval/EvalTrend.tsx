import type { EvalTrendPoint } from '@/services/decision/decisionEvalApi';
import { formatPercent } from './evalFormat';
import './evalMetricTypes';

const WIDTH = 240;
const HEIGHT = 56;

interface EvalTrendProps {
  points: EvalTrendPoint[];
}

/** Accuracy per finished run, one line per deployment. */
export function EvalTrend({ points }: EvalTrendProps) {
  const byDeployment = new Map<string, EvalTrendPoint[]>();
  for (const p of points) {
    if (p.accuracy === null) continue;
    byDeployment.set(p.deployment, [...(byDeployment.get(p.deployment) ?? []), p]);
  }
  if (byDeployment.size === 0) return null;
  return (
    <ul className="grid gap-3 sm:grid-cols-2" aria-label="Accuracy trend">
      {Array.from(byDeployment.entries()).map(([deployment, series]) => {
        const step = series.length > 1 ? WIDTH / (series.length - 1) : 0;
        const coords = series.map((p, i) => `${(i * step).toFixed(1)},${(HEIGHT - 4 - (p.accuracy ?? 0) * (HEIGHT - 8)).toFixed(1)}`);
        const last = series[series.length - 1];
        return (
          <li key={deployment} className="rounded border border-line p-3">
            <div className="flex items-baseline justify-between gap-2">
              <span className="truncate font-mono text-meta text-steel">{deployment}</span>
              <span className="font-mono text-ui-text text-ink">
                {formatPercent(last.accuracy)}
                {last.n_cases != null && (
                  <span className="ml-1.5 font-sans text-meta text-steel">
                    {last.n_correct != null ? `${last.n_correct} of ${last.n_cases}` : last.n_cases} cases
                  </span>
                )}
              </span>
            </div>
            <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="mt-2 h-14 w-full text-signal" role="img" aria-label={`${deployment} accuracy over ${series.length} runs`}>
              <polyline points={coords.join(' ')} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
              {coords.map((c, i) => (
                <circle key={i} cx={c.split(',')[0]} cy={c.split(',')[1]} r="3" fill="currentColor" />
              ))}
            </svg>
            <p className="mt-1 text-meta text-steel">
              {series.length} {series.length === 1 ? 'run' : 'runs'}
            </p>
          </li>
        );
      })}
    </ul>
  );
}
