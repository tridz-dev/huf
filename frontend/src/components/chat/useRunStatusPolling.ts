import { useEffect, useMemo, useRef, type Dispatch, type SetStateAction } from 'react';
import { getAgentRunStatus } from '@/services/chatApi';
import { applyPolledRunStatus } from './chatMessageList.mappers';
import type { MessageType } from './types';

export const RUN_STATUS_POLL_GRACE_MS = 8000;
export const RUN_STATUS_POLL_INTERVAL_MS = 5000;

function isPendingRun(message: MessageType): boolean {
  return message.runStatus === 'Queued' || message.runStatus === 'Started';
}

/**
 * Polling fallback for queued agent runs.
 *
 * The socket normally drives the pending bubble lifecycle via
 * `agent_run_status` events. If one of those events is missed the bubble
 * would stay Queued/Started forever, so while pending runs exist we poll
 * `get_agent_run_status` and replay the same mapper transitions the socket
 * handler would apply. Polling stops when no pending runs remain.
 *
 * The server is the only source of truth for how a run ended, so there is no
 * client-side deadline: a long run that is still Started stays pending instead
 * of being declared Failed after a fixed time (B-09).
 */
export function useRunStatusPolling(
  messages: MessageType[],
  setMessages: Dispatch<SetStateAction<MessageType[]>>,
  conversationId: string | null
) {
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const inFlightRef = useRef(false);

  // Joined key only changes when the set of pending runs changes, so a
  // Queued -> Started socket transition does not restart the timers.
  const pendingKey = useMemo(
    () => messages.filter(isPendingRun).map((message) => message.key).join(','),
    [messages]
  );

  useEffect(() => {
    if (!conversationId || !pendingKey) {
      return;
    }

    const runIds = pendingKey.split(',');

    const pollOnce = async () => {
      if (inFlightRef.current) return;
      inFlightRef.current = true;
      try {
        await Promise.all(
          runIds.map(async (runId) => {
            const current = messagesRef.current.find((message) => message.key === runId);
            if (!current || !isPendingRun(current)) return;

            try {
              const result = await getAgentRunStatus(runId);
              if (!result?.status || result.status === current.runStatus) return;
              setMessages((prev) => applyPolledRunStatus(prev, result, conversationId));
            } catch (error) {
              // A failed poll must not kill the fallback; the next tick retries.
              console.error('Error polling agent run status:', error);
            }
          })
        );
      } finally {
        inFlightRef.current = false;
      }
    };

    // Give the socket a grace period to deliver its events before polling.
    let intervalId: ReturnType<typeof setInterval> | undefined;
    const graceTimeoutId = setTimeout(() => {
      void pollOnce();
      intervalId = setInterval(() => {
        void pollOnce();
      }, RUN_STATUS_POLL_INTERVAL_MS);
    }, RUN_STATUS_POLL_GRACE_MS);

    return () => {
      clearTimeout(graceTimeoutId);
      if (intervalId) {
        clearInterval(intervalId);
      }
    };
  }, [pendingKey, conversationId, setMessages]);
}
