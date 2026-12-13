import { useEffect, useMemo, useState } from 'react';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import type { MessageType } from '../types';
import { CANCELLED_BY_USER } from '../composer/runControl';

/** An Agent Run that ended in Failure. The failure lives only on the run record. */
export interface FailedRun {
  name: string;
  prompt?: string | null;
  creation: string;
  error_message?: string | null;
}

export const FAILED_RUN_FALLBACK_ERROR = 'The run failed before it could produce an answer.';

export async function getFailedConversationRuns(conversationId: string): Promise<FailedRun[]> {
  const runs = (await db.getDocList(doctype['Agent Run'], {
    fields: ['name', 'prompt', 'creation', 'error_message'],
    filters: [
      ['conversation', '=', conversationId],
      ['status', '=', 'Failed'],
      ['is_child', '=', 0],
    ],
    orderBy: { field: 'creation', order: 'desc' },
    limit: 50,
  })) as FailedRun[];
  // Stopped runs are restored by useCancelledRuns, with their own marker.
  return runs.filter((run) => run.error_message?.trim() !== CANCELLED_BY_USER);
}

const content = (message: MessageType) => message.versions[0]?.content?.trim() ?? '';

/**
 * Put the failure of runs that failed server-side back into the transcript, as
 * an assistant-position error row (rendered by ChatErrorCard, with Retry), so a
 * failed turn is never followed by silence after a reload (U-23 / B-18).
 * Idempotent; never invents a user turn, so a run whose prompt cannot be
 * matched to a loaded message is skipped.
 */
export function withFailedRuns(messages: MessageType[], runs: FailedRun[]): MessageType[] {
  if (runs.length === 0) return messages;
  const result = [...messages];

  for (const run of [...runs].sort((a, b) => a.creation.localeCompare(b.creation))) {
    if (run.prompt?.startsWith('[SILENT_TRIGGER]')) continue;
    const markerKey = `failed-${run.name}`;
    if (result.some((m) => m.key === markerKey || m.key === `cancelled-${run.name}`)) continue;

    const own = result.filter((m) => m.agentRunId === run.name || m.key === run.name);
    // A live bubble already shows (or is about to show) how the run ended.
    if (own.some((m) => m.from === 'assistant' && (m.error || m.stopping || m.runStatus === 'Queued' || m.runStatus === 'Started'))) {
      continue;
    }

    let at = -1;
    if (own.length > 0) {
      at = result.indexOf(own[own.length - 1]);
    } else {
      const prompt = run.prompt?.trim();
      if (prompt) {
        for (let i = result.length - 1; i >= 0; i -= 1) {
          if (result[i].from === 'user' && content(result[i]) === prompt) {
            at = i;
            break;
          }
        }
      }
    }
    if (at < 0) continue;

    result.splice(at + 1, 0, {
      key: markerKey,
      from: 'assistant',
      agentRunId: run.name,
      runStatus: 'Failed',
      error: run.error_message?.trim() || FAILED_RUN_FALLBACK_ERROR,
      versions: [{ id: markerKey, content: '' }],
    });
  }

  return result;
}

/** Loaded messages with the failure of server-failed runs put back (survives reload). */
export function useFailedRuns(chatId: string | null, refreshKey: unknown, messages: MessageType[]): MessageType[] {
  const [loaded, setLoaded] = useState<{ chatId: string; runs: FailedRun[] } | null>(null);

  useEffect(() => {
    if (!chatId) return;
    let stale = false;
    getFailedConversationRuns(chatId)
      .then((runs) => {
        if (!stale) setLoaded({ chatId, runs });
      })
      .catch((error: unknown) => console.error('Error loading failed runs:', error));
    return () => {
      stale = true;
    };
  }, [chatId, refreshKey]);

  return useMemo(
    () => (chatId && loaded?.chatId === chatId ? withFailedRuns(messages, loaded.runs) : messages),
    [chatId, loaded, messages]
  );
}
