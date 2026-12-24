import type { AgentRunStatusEvent } from '@/hooks/useChatSocket';
import type { MessageType } from '../types';
import { upsertWaitingAuthentication } from '../realtime/waitingAuth';

/** Canonical run lifecycle statuses match the Agent Run doctype Select options. */
export const CANONICAL_RUN_STATUSES: Record<string, AgentRunStatusEvent['status']> = {
  queued: 'Queued',
  started: 'Started',
  success: 'Success',
  failed: 'Failed',
  'waiting authentication': 'Waiting Authentication',
};

function normalizeAgentRunStatusEvent(raw: Record<string, unknown>): AgentRunStatusEvent {
  const rawStatus = typeof raw.status === 'string' ? raw.status : '';
  const status =
    CANONICAL_RUN_STATUSES[rawStatus.trim().toLowerCase()] ??
    (rawStatus as AgentRunStatusEvent['status']) ??
    'Queued';
  return {
    ...raw,
    type: 'agent_run_status',
    agent_run_id: (raw.agent_run_id as string) ?? '',
    conversation_id: (raw.conversation_id as string) ?? '',
    session_id: raw.session_id as string | undefined,
    status,
    response: raw.response as string | undefined,
    error: raw.error as string | undefined,
    agent_message_id: raw.agent_message_id as string | undefined,
    sequence: typeof raw.sequence === 'number' ? raw.sequence : undefined,
    runtime_name: raw.runtime_name as string | undefined,
  } as AgentRunStatusEvent;
}

export function upsertAgentRunStatusFromSocket(
  prev: MessageType[],
  rawEvent: AgentRunStatusEvent | Record<string, unknown>
): MessageType[] {
  const event = normalizeAgentRunStatusEvent(
    typeof rawEvent?.type === 'string' ? (rawEvent as Record<string, unknown>) : (rawEvent as Record<string, unknown>)
  );

  if (!event.agent_run_id) return prev;

  const runIndex = prev.findIndex((msg) => msg.key === event.agent_run_id);

  const createPendingMessage = (content: string = ''): MessageType => ({
    key: event.agent_run_id,
    from: 'assistant',
    runStatus: event.status,
    agentRunId: event.agent_run_id,
    versions: [{ id: event.agent_run_id, content }],
  });

  if (event.status === 'Waiting Authentication') return upsertWaitingAuthentication(prev, runIndex, event);

  if (event.status === 'Queued' || event.status === 'Started') {
    if (runIndex >= 0) {
      const updated = [...prev];
      updated[runIndex] = {
        ...updated[runIndex],
        runStatus: event.status,
        agentRunId: event.agent_run_id || updated[runIndex].agentRunId,
        // A run that is (again) pending has not failed: drop an earlier error.
        error: undefined,
      };
      return updated;
    }
    return [...prev, createPendingMessage()];
  }

  if (event.status === 'Success') {
    if (runIndex < 0) {
      // If the persisted message already reconciled with this run, don't create a duplicate.
      if (event.agent_message_id && prev.some((msg) => msg.versions.some((v) => v.id === event.agent_message_id))) {
        return prev;
      }
      return [...prev, createPendingMessage(event.response ?? '')];
    }
    const updated = [...prev];
    const existing = updated[runIndex];
    updated[runIndex] = {
      ...existing,
      runStatus: 'Success',
      agentRunId: event.agent_run_id || existing.agentRunId,
      // A later success must not leave the earlier failure card showing (B-09).
      error: undefined,
      versions: existing.versions.map((v, i) =>
        i === 0 ? { ...v, content: event.response ?? v.content } : v
      ),
    };
    return updated;
  }

  if (event.status === 'Failed') {
    let targetIndex = runIndex;
    if (targetIndex < 0 && event.agent_message_id) {
      targetIndex = prev.findIndex(
        (msg) =>
          msg.key === event.agent_message_id ||
          msg.versions.some((v) => v.id === event.agent_message_id)
      );
    }
    if (targetIndex < 0) {
      return [
        ...prev,
        {
          key: event.agent_run_id,
          from: 'assistant',
          runStatus: 'Failed',
          agentRunId: event.agent_run_id,
          error: event.error,
          versions: [{ id: event.agent_run_id, content: event.error ?? '' }],
        },
      ];
    }
    const updated = [...prev];
    updated[targetIndex] = {
      ...updated[targetIndex],
      runStatus: 'Failed',
      agentRunId: event.agent_run_id || updated[targetIndex].agentRunId,
      error: event.error,
    };
    return updated;
  }

  return prev;
}

/**
 * The send request was answered: turn its placeholder bubble into the queued run's bubble.
 * The run's socket events can arrive before that answer and have created the bubble already.
 * Then the placeholder goes away: two bubbles with one key would leave the second one running forever.
 */
export function linkPlaceholderToRun(prev: MessageType[], placeholderKey: string, runId: string): MessageType[] {
  if (prev.some((msg) => msg.from === 'assistant' && (msg.key === runId || msg.agentRunId === runId))) {
    return prev.filter((msg) => msg.key !== placeholderKey);
  }
  return prev.map((msg) =>
    msg.key === placeholderKey
      ? { ...msg, key: runId, runStatus: 'Queued' as const, versions: [{ id: runId, content: '' }] }
      : msg
  );
}
