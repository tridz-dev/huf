import { useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { PageFrame } from '@/layouts/PageFrame';
import { Skeleton } from '@/components/ui/skeleton';
import { DecisionEmptyState } from '@/components/decision/DecisionEmptyState';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { EvalCompareView } from '@/components/decision/eval/EvalCompareView';
import { EvalRunReport } from '@/components/decision/eval/EvalRunReport';
import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import { usePermissions } from '@/contexts/PermissionsContext';
import { cancelEvalRun, useEvalRun } from '@/services/decision/decisionEvalApi';

interface RecomputeSummary {
  repaired?: number;
  unrecoverable?: number;
  note?: string;
}

/** Rebuild a finished run's aggregates from its stored results (needs decision.author). */
async function recomputeEvalRunMetrics(name: string): Promise<RecomputeSummary> {
  try {
    const res = await call.post('huf.ai.decision.evaluation.runner.recompute_eval_run_metrics', { name });
    return (res.message ?? {}) as RecomputeSummary;
  } catch (error) {
    handleFrappeError(error, 'Error recomputing metrics');
    throw error;
  }
}

/** `/decision-evals/runs/:run` shows the report; `?compare=a,b` shows the comparison. */
export default function EvalRunPage() {
  const { run: runName } = useParams<{ run: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const { hasCapability } = usePermissions();
  const canAuthor = hasCapability('decision.author');
  const { run, loading, error, reload } = useEvalRun(canAuthor ? runName : undefined);
  const [recomputing, setRecomputing] = useState(false);
  const comparing = searchParams.has('compare');
  const others = (searchParams.get('compare') ?? '').split(',').filter(Boolean);

  if (!canAuthor) {
    return (
      <PageFrame title="Evaluation run">
        <DecisionEmptyState title="You do not have access" description="Evaluation needs the decision author capability. Ask an admin to grant it." />
      </PageFrame>
    );
  }

  const setCompare = (names: string[]) =>
    setSearchParams({ compare: names.join(',') }, { replace: true });

  const cancel = async () => {
    if (!runName) return;
    try {
      await cancelEvalRun(runName);
      toast.success('Run cancelled');
      await reload();
    } catch {
      // handleFrappeError already surfaced the message.
    }
  };

  const recompute = async () => {
    if (!runName) return;
    setRecomputing(true);
    try {
      const out = await recomputeEvalRunMetrics(runName);
      const repaired = out.repaired ?? 0;
      const lost = out.unrecoverable ?? 0;
      const text = `${repaired} result${repaired === 1 ? '' : 's'} repaired, ${lost} unrecoverable`;
      if (lost > 0) toast.warning(`${text}. ${out.note ?? ''}`.trim());
      else toast.success(`Metrics recomputed: ${text}`);
      await reload();
    } catch {
      // handleFrappeError already surfaced the message.
    } finally {
      setRecomputing(false);
    }
  };

  return (
    <PageFrame
      title={comparing ? 'Compare runs' : 'Evaluation run'}
      meta={runName}
      actions={
        run ? (
          <Link to={`/decision-evals/${run.eval_set}`} className="text-ui-text text-signal-ink underline-offset-4 hover:underline">
            Back to set
          </Link>
        ) : undefined
      }
    >
      <div className="space-y-4">
        <RuntimeDisabledBanner />
        {loading && !run && <Skeleton className="h-64 w-full" data-testid="eval-run-loading" />}
        {!loading && !run && (
          <DecisionEmptyState
            title="Run not found"
            description={error ?? 'It may have been deleted, or you may not have access.'}
            action={{ label: 'Back to evaluation sets', onClick: () => navigate('/decision-evals') }}
          />
        )}
        {run &&
          (comparing ? (
            <EvalCompareView baseRun={run.name} evalSet={run.eval_set} initialOthers={others} onChange={setCompare} />
          ) : (
            <EvalRunReport
              run={run}
              canCancel
              onCancel={() => void cancel()}
              onRecompute={() => void recompute()}
              recomputing={recomputing}
              compareHref={`/decision-evals/runs/${run.name}?compare=`}
            />
          ))}
        {run && comparing && (
          <button
            type="button"
            className="text-ui-text text-signal-ink underline-offset-4 hover:underline"
            onClick={() => setSearchParams({}, { replace: true })}
          >
            Back to report
          </button>
        )}
      </div>
    </PageFrame>
  );
}
