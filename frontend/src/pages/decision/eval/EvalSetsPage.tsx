import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { PageFrame } from '@/layouts/PageFrame';
import { Skeleton } from '@/components/ui/skeleton';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { EvalSetEditor } from '@/components/decision/eval/EvalSetEditor';
import { EvalSetList } from '@/components/decision/eval/EvalSetList';
import { DecisionEmptyState } from '@/components/decision/DecisionEmptyState';
import { usePermissions } from '@/contexts/PermissionsContext';
import { listEvalSets, type EvalSetSummary } from '@/services/decision/decisionEvalApi';

/** `/decision-evals` lists sets; `/decision-evals/:set` edits one (`new` creates). */
export default function EvalSetsPage() {
  const { set } = useParams<{ set?: string }>();
  const { hasCapability } = usePermissions();
  const canAuthor = hasCapability('decision.author');
  const [sets, setSets] = useState<EvalSetSummary[] | null>(null);

  useEffect(() => {
    if (set || !canAuthor) return;
    listEvalSets()
      .then(setSets)
      .catch(() => setSets([]));
  }, [set, canAuthor]);

  if (!canAuthor) {
    return (
      <PageFrame title="Evaluation sets">
        <DecisionEmptyState title="You do not have access" description="Evaluation needs the decision author capability. Ask an admin to grant it." />
      </PageFrame>
    );
  }

  return (
    <PageFrame
      title={set ? (set === 'new' ? 'New evaluation set' : 'Evaluation set') : 'Evaluation sets'}
      meta={!set && sets ? `${sets.length} ${sets.length === 1 ? 'set' : 'sets'}` : undefined}
    >
      <div className="space-y-4">
        <RuntimeDisabledBanner />
        {set ? <EvalSetEditor setName={set} /> : sets === null ? <Skeleton className="h-48 w-full" data-testid="eval-sets-loading" /> : <EvalSetList sets={sets} canAuthor={canAuthor} />}
      </div>
    </PageFrame>
  );
}
