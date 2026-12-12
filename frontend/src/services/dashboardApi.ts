import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { handleFrappeError } from '@/lib/frappe-error';
import { fetchDocCount } from './utilsApi';
import { AgentRunDoc } from './agentRunApi';
import { getFlowDefinitions, listFlowRuns } from './flowApi';
import { mapBackendStatusToFrontend } from './flowSerializer';
import { loadSiteTimezone, getSiteTimezone } from '@/lib/serverTime';
import type { FlowStatus } from '@/types/flow.types';

export interface DashboardFlowItem {
  id: string;
  name: string;
  status: FlowStatus;
  runCount: number;
  lastRunAt: string | null;
}

/**
 * Lower bound for "last 7 days", formatted as a naive datetime in the site time zone
 * (Frappe stores and compares `creation` in site time). No upper bound: nothing is created
 * in the future, and an upper bound built from the browser clock excludes recent runs when
 * the browser and site zones differ.
 */
async function getLast7DaysFilters(): Promise<Array<[string, string, unknown]>> {
  await loadSiteTimezone();
  const sevenDaysAgo = new Date(Date.now() - 7 * 24 * 60 * 60 * 1000);
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: getSiteTimezone() ?? undefined,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).formatToParts(sevenDaysAgo);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? '00';
  const formatted = `${get('year')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}:${get('second')}`;
  return [['creation', '>=', formatted]];
}

/**
 * Fetch the count of agent runs in the last 7 days. Returns undefined on failure so the UI
 * can show an empty state instead of a misleading 0.
 */
export async function getAgentRunsCountLast7Days(): Promise<number | undefined> {
  try {
    const filters = await getLast7DaysFilters();
    const count = await fetchDocCount(doctype['Agent Run'], filters);
    return count ?? undefined;
  } catch (error) {
    handleFrappeError(error, 'Error fetching agent runs count for last 7 days');
    return undefined;
  }
}

/**
 * Fetch the last 10 agent runs for dashboard
 */
export async function getRecentAgentRuns(): Promise<AgentRunDoc[]> {
  try {
    const runs = await db.getDocList(doctype['Agent Run'], {
      fields: ['name', 'agent', 'conversation', 'start_time', 'end_time', 'status'],
      limit: 10,
      orderBy: { field: 'creation', order: 'desc' },
    });
    
    return runs as AgentRunDoc[];
  } catch (error) {
    handleFrappeError(error, 'Error fetching recent agent runs');
  }
}

/**
 * Fetch active flows with run stats for the dashboard preview
 */
export async function getDashboardActiveFlows(limit = 10): Promise<DashboardFlowItem[]> {
  try {
    const items = await getFlowDefinitions();
    const active = items
      .filter((f) => f.status === 'Active')
      .slice(0, limit);

    return Promise.all(
      active.map(async (flow) => {
        try {
          const [runCount, recentRuns] = await Promise.all([
            fetchDocCount(doctype['Agent Flow Run'], [['flow_id', '=', flow.flow_id], ['run_mode', '!=', 'Test']]),
            listFlowRuns(flow.flow_id, undefined, 1, 'real'),
          ]);

          return {
            id: flow.flow_id,
            name: flow.flow_name,
            status: mapBackendStatusToFrontend(flow.status),
            runCount: runCount ?? 0,
            lastRunAt: recentRuns[0]?.started_at ?? null,
          };
        } catch (error) {
          // One flow's run stats being denied/unavailable must not blank the
          // whole active-flows widget - show it with unknown stats instead.
          console.error(`Error fetching run stats for flow ${flow.flow_id}:`, error);
          return {
            id: flow.flow_id,
            name: flow.flow_name,
            status: mapBackendStatusToFrontend(flow.status),
            runCount: 0,
            lastRunAt: null,
          };
        }
      })
    );
  } catch (error) {
    handleFrappeError(error, 'Error fetching dashboard active flows');
    return [];
  }
}
