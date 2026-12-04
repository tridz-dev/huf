import { usePermissions } from '@/contexts/PermissionsContext';

/** Which Executions tabs this role may read: analytics need "see all agents", flow runs need the flows role, decisions need the decision role. */
export function useExecutionsAccess() {
  const { hasCapability } = usePermissions();
  const canSeeAnalytics = hasCapability('agent.view_all');
  const canSeeFlowRuns = hasCapability('flows.use');
  const canSeeDecisions = hasCapability('decision.run');
  const allows = (tab: string) =>
    tab === 'analytics' ? canSeeAnalytics : tab === 'flow-runs' ? canSeeFlowRuns : tab === 'decisions' ? canSeeDecisions : true;
  return { canSeeAnalytics, canSeeFlowRuns, canSeeDecisions, allows };
}
