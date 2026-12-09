import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { ToneDot, TONE_TEXT } from '@/components/patterns/tones';
import { cn } from '@/lib/utils';
import {
  compareEvalRuns,
  listEvalRuns,
  type EvalCompare,
  type EvalMetricKey,
  type EvalRunSummary,
} from '@/services/decision/decisionEvalApi';
import { METRIC_LABELS, describeDelta, formatMetric } from './evalFormat';

const COLUMNS: EvalMetricKey[] = ['accuracy', 'macro_f1', 'mae', 'error_rate', 'p95_latency_ms', 'total_cost', 'cost_per_correct'];

interface EvalCompareViewProps {
  /** The run the user came from; always the baseline. */
  baseRun: string;
  evalSet: string;
  initialOthers?: string[];
  onChange?: (names: string[]) => void;
}

/** Side-by-side metrics with deltas against the first run, plus cases whose result flipped. */
export function EvalCompareView({ baseRun, evalSet, initialOthers = [], onChange }: EvalCompareViewProps) {
  const [candidates, setCandidates] = useState<EvalRunSummary[]>([]);
  const [others, setOthers] = useState<string[]>(initialOthers);
  const [result, setResult] = useState<EvalCompare | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listEvalRuns({ eval_set: evalSet, limit: 50 })
      .then((runs) => setCandidates(runs.filter((r) => r.name !== baseRun && r.status === 'Done')))
      .catch(() => setCandidates([]));
  }, [evalSet, baseRun]);

  useEffect(() => {
    if (others.length === 0) {
      setResult(null);
      return;
    }
    setLoading(true);
    setError(null);
    compareEvalRuns([baseRun, ...others])
      .then(setResult)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Could not compare these runs'))
      .finally(() => setLoading(false));
  }, [baseRun, others]);

  const toggle = (name: string, checked: boolean) => {
    const next = checked ? [...others, name].slice(0, 3) : others.filter((n) => n !== name);
    setOthers(next);
    onChange?.(next);
  };

  return (
    <div className="space-y-6">
      <section aria-labelledby="compare-pick-heading" className="space-y-2">
        <h2 id="compare-pick-heading" className="text-body-text font-medium text-ink">
          Compare <span className="font-mono">{baseRun}</span> with
        </h2>
        {candidates.length === 0 ? (
          <p className="text-ui-text text-steel">There are no other finished runs of this set yet.</p>
        ) : (
          <ul className="flex flex-wrap gap-2">
            {candidates.map((run) => {
              const checked = others.includes(run.name);
              return (
                <li key={run.name}>
                  <Label className="flex cursor-pointer items-center gap-2 rounded border border-line px-3 py-1.5 text-ui-text">
                    <Checkbox
                      checked={checked}
                      disabled={!checked && others.length >= 3}
                      onCheckedChange={(value) => toggle(run.name, value === true)}
                      aria-label={`Compare with ${run.name}`}
                    />
                    <span className="font-mono">{run.name}</span>
                    <span className="text-meta text-steel">v{run.policy_version ?? '–'}</span>
                  </Label>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {error && (
        <p role="alert" className="rounded border border-destructive/40 p-3 text-ui-text text-destructive">
          {error}
        </p>
      )}
      {loading && <Skeleton className="h-32 w-full" />}

      {result && !loading && (
        <>
          {!result.same_set && (
            <p className="rounded border border-line p-3 text-ui-text text-steel">These runs used different eval sets, so the numbers are not directly comparable.</p>
          )}
          {result.same_set && !result.fingerprint_match && (
            <p className="rounded border border-line p-3 text-ui-text text-steel">The cases changed between these runs, so per-case differences are hidden.</p>
          )}
          <div className="overflow-x-auto rounded border border-line">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Run</TableHead>
                  <TableHead>Deployment</TableHead>
                  <TableHead className="text-right">Version</TableHead>
                  {COLUMNS.map((key) => (
                    <TableHead key={key} className="text-right">
                      {METRIC_LABELS[key]}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {result.rows.map((row) => (
                  <TableRow key={`${row.run}:${row.deployment}`} data-testid={`compare-${row.run}-${row.deployment}`}>
                    <TableCell className="font-mono">
                      <Link to={`/decision-evals/runs/${row.run}`} className="text-signal-ink underline-offset-4 hover:underline">
                        {row.run}
                      </Link>
                    </TableCell>
                    <TableCell className="font-mono">{row.deployment}</TableCell>
                    <TableCell className="text-right font-mono">v{row.policy_version ?? '–'}</TableCell>
                    {COLUMNS.map((key) => {
                      const delta = row.deltas ? describeDelta(key, row.deltas[key]) : null;
                      return (
                        <TableCell key={key} className="text-right">
                          <span className="font-mono">{formatMetric(key, row.metrics[key])}</span>
                          {delta && delta.text !== '–' && (
                            <span className={cn('mt-0.5 flex items-center justify-end gap-1 text-meta', TONE_TEXT[delta.tone])} data-testid={`delta-${row.run}-${row.deployment}-${key}`}>
                              <ToneDot tone={delta.tone} />
                              {delta.text}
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

          {result.fingerprint_match && (
            <section aria-labelledby="compare-flips-heading" className="space-y-2">
              <h2 id="compare-flips-heading" className="text-body-text font-medium text-ink">
                Cases that changed <span className="font-mono text-steel">{result.case_diffs.length}</span>
              </h2>
              {result.case_diffs.length === 0 ? (
                <p className="text-ui-text text-steel">Every case has the same result in every run.</p>
              ) : (
                <div className="overflow-x-auto rounded border border-line">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Case</TableHead>
                        <TableHead>Deployment</TableHead>
                        {result.runs.map((run) => (
                          <TableHead key={run.name} className="font-mono">
                            {run.name}
                          </TableHead>
                        ))}
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {result.case_diffs.map((diff) => (
                        <TableRow key={`${diff.case_idx}:${diff.deployment}`}>
                          <TableCell className="font-mono">#{diff.case_idx + 1}</TableCell>
                          <TableCell className="font-mono">{diff.deployment}</TableCell>
                          {result.runs.map((run) => (
                            <TableCell key={run.name}>
                              <span className={cn('inline-flex items-center gap-1.5 text-ui-text', diff.by_run[run.name] ? TONE_TEXT.ready : TONE_TEXT.error)}>
                                <ToneDot tone={diff.by_run[run.name] ? 'ready' : 'error'} />
                                {diff.by_run[run.name] ? 'Correct' : 'Wrong'}
                              </span>
                            </TableCell>
                          ))}
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </section>
          )}
        </>
      )}

      {!result && !loading && others.length === 0 && candidates.length > 0 && (
        <p className="text-ui-text text-steel">Pick one or more runs above to see the differences.</p>
      )}
      {others.length > 0 && (
        <Button variant="link" size="sm" className="h-auto p-0" onClick={() => { setOthers([]); onChange?.([]); }}>
          Clear selection
        </Button>
      )}
    </div>
  );
}
