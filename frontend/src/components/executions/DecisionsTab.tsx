import { PageFrame } from '@/layouts/PageFrame';
import { RuntimeDisabledBanner } from '@/components/decision/RuntimeDisabledBanner';
import { DecisionAnalyticsSection } from '@/components/executions/DecisionAnalyticsSection';
import { DecisionCallsList } from '@/components/executions/DecisionCallsList';
import { ExecutionsTabsBar } from '@/components/executions/ExecutionsTabsBar';

/** The "Decisions" tab on Executions: the list of decision calls. */
export function ExecutionsDecisionsTab() {
  return (
    <PageFrame title="Executions" tabs={<ExecutionsTabsBar active="decisions" />}>
      <RuntimeDisabledBanner />
      <div className="mb-4">
        <DecisionAnalyticsSection />
      </div>
      <DecisionCallsList />
    </PageFrame>
  );
}
