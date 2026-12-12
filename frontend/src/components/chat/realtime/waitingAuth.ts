import type { AgentRunStatusEvent } from '@/hooks/useChatSocket';
import type { MessageType } from '../types';

/**
 * A run parked on subscription-runtime login is a normal, recoverable waiting state (never an
 * error). Sets `runtimeName` so the chat message can render the sign-in card.
 */
export function upsertWaitingAuthentication(
  prev: MessageType[],
  runIndex: number,
  event: AgentRunStatusEvent,
): MessageType[] {
  if (runIndex >= 0) {
    const updated = [...prev];
    updated[runIndex] = {
      ...updated[runIndex],
      runStatus: 'Waiting Authentication',
      agentRunId: event.agent_run_id || updated[runIndex].agentRunId,
      runtimeName: event.runtime_name || updated[runIndex].runtimeName,
    };
    return updated;
  }
  return [
    ...prev,
    {
      key: event.agent_run_id,
      from: 'assistant',
      runStatus: 'Waiting Authentication',
      agentRunId: event.agent_run_id,
      runtimeName: event.runtime_name,
      versions: [{ id: event.agent_run_id, content: '' }],
    },
  ];
}
