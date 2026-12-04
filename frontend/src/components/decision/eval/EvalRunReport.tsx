import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { NativeSelect } from '@/components/ui/select';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { StatusSentence } from '@/components/patterns/StatusSentence';
import { ACTIVE_STATUSES, type EvalRun } from '@/services/decision/decisionEvalApi';
import { CalibrationChart } from './CalibrationChart';
import { ConfusionMatrix } from './ConfusionMatrix';
import { EvalFailuresTable } from './EvalFailuresTable';
import { EvalMetricsTable } from './EvalMetricsTable';
import {
  CURRENT_METRICS_VERSION,
  describeCounts,
  formatNumber,
  formatPercent,
  metricsVersionOf,
  pillForRunStatus,
  questionCounts,
  toneForRunStatus,
} from './evalFormat';
import './evalMetricTypes';

interface EvalRunReportProps {
  run: EvalRun;
  canCancel?: boolean;
  onCancel?: () => void;
  compareHref?: string;
  /** Rebuild the stored aggregates with the current metric definitions. */
  onRecompute?: () => void;
  recomputing?: boolean;
}

/** The report for one run: status, metrics per deployment, per-question detail, failures. */
export function EvalRunReport({ run, canCancel, onCancel, compareHref, onRecompute, recomputing }: EvalRunReportProps) {
  const metrics = run.metrics?.by_deployment ?? {};
  const deploymentNames = Object.keys(metrics);
  const questionIds = useMemo(
    () => Array.from(new Set(deploymentNames.flatMap((d) => Object.keys(metrics[d].per_question)))).sort(),
    [deploymentNames, metrics]
  );
  const [question, setQuestion] = useState<string | null>(null);
  const [deployment, setDeployment] = useState<string | null>(null);
  const activeQuestion = question && questionIds.includes(question) ? question : questionIds[0];
  const activeDeployment = deployment && deploymentNames.includes(deployment) ? deployment : deploymentNames[0];
  const detail = activeDeployment && activeQuestion ? metrics[activeDeployment]?.per_question[activeQuestion] : undefined;
  const counts = detail ? questionCounts(detail) : null;
  const active = ACTIVE_STATUSES.includes(run.status);
  const pct = run.progress.total ? (run.progress.done / run.progress.total) * 100 : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <Badge variant={pillForRunStatus(run.status)} data-testid="run-status">
            {run.status}
          </Badge>
          <StatusSentence
            tone={toneForRunStatus(run.status)}
            live={active}
            parts={[
              <span key="set">
                Set <Link to={`/decision-evals/${run.eval_set}`} className="font-mono text-signal-ink underline-offset-4 hover:underline">{run.eval_set}</Link>
              </span>,
              <span key="policy">
                Policy{' '}
                <Link
                  to={`/decision-policies/${encodeURIComponent(run.policy)}/versions`}
                  className="text-signal-ink underline-offset-4 hover:underline"
                >
                  {run.policy}
                </Link>{' '}
                <span className="font-mono">v{run.policy_version ?? '–'}</span>
              </span>,
              <span key="calls" className="font-mono">
                {run.progress.done}/{run.progress.total} calls
              </span>,
            ]}
          />
        </div>
        <div className="flex gap-2">
          {compareHref && (
            <Button asChild variant="outline" size="sm">
              <Link to={compareHref}>Compare runs</Link>
            </Button>
          )}
          {canCancel && active && (
            <Button variant="outline" size="sm" onClick={onCancel}>
              Cancel run
            </Button>
          )}
        </div>
      </div>

      {active && <Progress value={pct} aria-label="Run progress" />}
      {run.error && (
        <p role="alert" className="rounded border border-destructive/40 p-3 text-ui-text text-destructive">
          {run.error}
        </p>
      )}
      {!active && deploymentNames.length > 0 && metricsVersionOf(run) < CURRENT_METRICS_VERSION && (
        <div
          role="status"
          data-testid="older-metrics-note"
          className="flex flex-wrap items-center justify-between gap-3 rounded border border-line p-3 text-ui-text text-steel"
        >
          <p>
            These figures were computed by an older version of the report (version {metricsVersionOf(run)}, current {CURRENT_METRICS_VERSION}). Counts of
            undecided answers and the calibration per question may differ from a fresh computation.
          </p>
          {onRecompute && (
            <Button variant="outline" size="sm" onClick={onRecompute} disabled={recomputing}>
              {recomputing ? 'Recomputing…' : 'Recompute'}
            </Button>
          )}
        </div>
      )}
      {run.results.some((r) => r.not_recomputable) && (
        <p role="status" data-testid="not-recomputable-note" className="rounded border border-line p-3 text-ui-text text-steel">
          {run.results.filter((r) => r.not_recomputable).length} result(s) could not be rebuilt because their stored decision call or answers are missing. They are
          left out of the metrics and the failures list.
        </p>
      )}
      {run.set_changed && (
        <p className="rounded border border-line p-3 text-ui-text text-steel">
          The cases in this set have changed since the run started. Failures below show the current labels, so they may not match what the run saw.
        </p>
      )}

      {deploymentNames.length > 0 && (
        <section aria-labelledby="eval-metrics-heading" className="space-y-3">
          <h2 id="eval-metrics-heading" className="text-body-text font-medium text-ink">
            Metrics
          </h2>
          <EvalMetricsTable metrics={metrics} />
        </section>
      )}

      {detail && activeQuestion && activeDeployment && (
        <section aria-labelledby="eval-detail-heading" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="eval-detail-heading" className="text-body-text font-medium text-ink">
              By question
            </h2>
            <div className="flex flex-wrap gap-2">
              {questionIds.length > 1 && (
                <NativeSelect size="sm" aria-label="Question" value={activeQuestion} onChange={(e) => setQuestion(e.target.value)}>
                  {questionIds.map((q) => (
                    <option key={q} value={q}>
                      {q}
                    </option>
                  ))}
                </NativeSelect>
              )}
              {deploymentNames.length > 1 && (
                <NativeSelect size="sm" aria-label="Deployment detail" value={activeDeployment} onChange={(e) => setDeployment(e.target.value)}>
                  {deploymentNames.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </div>
          </div>
          <p className="text-ui-text text-steel">
            <span className="capitalize">{detail.type}</span> question · accuracy{' '}
            <span className="font-mono text-ink">{formatPercent(detail.accuracy)}</span>
            {detail.n_correct !== undefined && (
              <>
                {' '}(<span className="font-mono text-ink">{detail.n_correct}</span> of <span className="font-mono text-ink">{detail.n}</span>{' '}
                {detail.n === 1 ? 'case' : 'cases'})
              </>
            )}
            {detail.n_correct === undefined && (
              <>
                {' '}over <span className="font-mono text-ink">{detail.n}</span> cases
              </>
            )}
            {counts && (
              <>
                {' '}· <span className="font-mono text-ink" data-testid="question-counts">{describeCounts(counts)}</span>
                {detail.n_undecided !== undefined && (
                  <>
                    {' '}· accuracy on answered{' '}
                    <span className="font-mono text-ink" data-testid="answered-accuracy">{formatPercent(detail.answered_accuracy ?? null)}</span>{' '}
                    (<span className="font-mono text-ink">{detail.n_correct ?? 0}</span> of{' '}
                    <span className="font-mono text-ink">{counts.answered}</span>) · answered{' '}
                    <span className="font-mono text-ink" data-testid="answered-rate">{formatPercent(counts.answered / (counts.total || 1))}</span> ·{' '}
                    <span className="font-mono text-ink" data-testid="undecided-count">{counts.undecided}</span> undecided (
                    <span className="font-mono text-ink">{formatPercent(counts.undecided / (counts.total || 1))}</span>, counted wrong, no confidence)
                  </>
                )}
              </>
            )}
            {detail.macro_f1 !== undefined && detail.macro_f1 !== null && (
              <>
                {' '}· macro F1 <span className="font-mono text-ink">{formatPercent(detail.macro_f1)}</span> over{' '}
                {Object.values(detail.per_label ?? {}).filter((stats) => stats.support > 0).length} labels
              </>
            )}
            {detail.mae !== undefined && detail.mae !== null && (
              <>
                {' '}· MAE <span className="font-mono text-ink">{formatNumber(detail.mae)}</span>
                {detail.n_scored !== undefined && <> over {detail.n_scored} scored</>}
              </>
            )}
          </p>
          {detail.confusion && <ConfusionMatrix matrix={detail.confusion} />}
          {detail.per_label && Object.keys(detail.per_label).length > 0 && (
            <div className="overflow-x-auto rounded border border-line">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Label</TableHead>
                    <TableHead className="text-right">Precision</TableHead>
                    <TableHead className="text-right">Recall</TableHead>
                    <TableHead className="text-right">F1</TableHead>
                    <TableHead className="text-right">Support</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {Object.entries(detail.per_label).map(([label, stats]) => (
                    <TableRow key={label}>
                      <TableCell className="font-medium">{label}</TableCell>
                      <TableCell className="text-right font-mono">{formatPercent(stats.precision)}</TableCell>
                      <TableCell className="text-right font-mono">{formatPercent(stats.recall)}</TableCell>
                      <TableCell className="text-right font-mono">{formatPercent(stats.f1)}</TableCell>
                      <TableCell className="text-right font-mono">{stats.support}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
          <div className="space-y-2">
            <h3 className="text-ui-text font-medium text-ink">Calibration</h3>
            {detail.calibration ? (
              <CalibrationChart calibration={detail.calibration} />
            ) : (
              <p className="text-ui-text text-steel" data-testid="calibration-needs-recompute">
                Calibration per question is not stored for this run. Recompute it to see it.
              </p>
            )}
          </div>
        </section>
      )}

      <EvalFailuresTable run={run} />
    </div>
  );
}
