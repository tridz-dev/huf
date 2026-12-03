import { PageFrame } from '@/layouts/PageFrame';
import { DecisionCallsList } from '@/components/executions/DecisionCallsList';
import { ExecutionsTabsBar } from '@/components/executions/ExecutionsTabsBar';

/** The "Decisions" tab on Executions: the list of decision calls. */
export function ExecutionsDecisionsTab() {
  return (
    <PageFrame title="Executions" tabs={<ExecutionsTabsBar active="decisions" />}>
      <DecisionCallsList />
    </PageFrame>
  );
}
