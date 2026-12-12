import { db } from '@/lib/frappe-sdk';
import { getStreamRunId } from '@/components/chat/composer/activeRun';

/** Saved tool results of one agent run, oldest first. Lets cards (e.g. an approval) show while the run is still open. */
export async function getRunToolResults(runId: string): Promise<string[]> {
  const rows = (await db.getDocList('Agent Message', {
    fields: ['content'],
    filters: [['agent_run', '=', runId], ['kind', '=', 'Tool Result']],
    orderBy: { field: 'creation', order: 'asc' },
    limit: 50,
  })) as Array<{ content?: string }>;
  return rows.map((r) => r.content ?? '').filter(Boolean);
}

/**
 * Tool results of the streamed turn in flight. The stream's run id is cleared when the connection drops
 * while an approval is pending, so the last id seen is kept in `seen` and reused until the turn ends.
 */
export async function getStreamingToolResults(seen: { runId: string | null }): Promise<string[]> {
  seen.runId = getStreamRunId() ?? seen.runId;
  return seen.runId ? getRunToolResults(seen.runId) : [];
}
