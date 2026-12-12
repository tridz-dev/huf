import { useCallback, useEffect, useMemo, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { getAgentRunStatus } from '@/services/chatApi';
import { applyPolledRunStatus } from './chatMessageList.mappers';
import type { MessageType } from './types';

export const RUN_STATUS_POLL_GRACE_MS = 8000;
export const RUN_STATUS_POLL_INTERVAL_MS = 5000;
/** After this long a pending run gets a neutral "Still running" hint (never a client-side failure). */
export const RUN_STILL_RUNNING_AFTER_MS = 10 * 60 * 1000;

/** Milliseconds until the "Still running" hint should appear for a run first seen at `startedAt`. */
export function msUntilStillRunning(startedAt: number, now: number): number {
  return Math.max(0, startedAt + RUN_STILL_RUNNING_AFTER_MS - now);
}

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
export interface RunStatusPolling {
  /** Pending runs that have been going for over 10 minutes. */
  stalledRuns: ReadonlySet<string>;
  /** Re-queries one run now and applies whatever the server reports. */
  checkStatus: (runId: string) => Promise<void>;
}

export function useRunStatusPolling(
  messages: MessageType[],
  setMessages: Dispatch<SetStateAction<MessageType[]>>,
  conversationId: string | null
): RunStatusPolling {
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const inFlightRef = useRef(false);

  // Joined key only changes when the set of pending runs changes, so a
  // Queued -> Started socket transition does not restart the timers.
  const pendingKey = useMemo(
    () => messages.filter(isPendingRun).map((message) => message.key).join(','),
    [messages]
  );

  const [stalledRuns, setStalledRuns] = useState<ReadonlySet<string>>(new Set());
  const startedAtRef = useRef(new Map<string, number>());
  const [restartTick, setRestartTick] = useState(0);

  // Per-run 10-minute hint timers. Only the hint changes; status always
  // comes from the server.
  useEffect(() => {
    const ids = pendingKey ? pendingKey.split(',') : [];
    const now = Date.now();
    const started = startedAtRef.current;
    for (const id of [...started.keys()]) if (!ids.includes(id)) started.delete(id);
    setStalledRuns((prev) => {
      const next = new Set([...prev].filter((id) => ids.includes(id)));
      return next.size === prev.size ? prev : next;
    });
    const timers = ids.map((id) => {
      if (!started.has(id)) started.set(id, now);
      const wait = msUntilStillRunning(started.get(id)!, now);
      return setTimeout(() => {
        setStalledRuns((prev) => (prev.has(id) ? prev : new Set(prev).add(id)));
      }, wait);
    });
    return () => timers.forEach(clearTimeout);
  }, [pendingKey, restartTick]);

  const checkStatus = useCallback(
    async (runId: string) => {
      if (!conversationId) return;
      try {
        const result = await getAgentRunStatus(runId);
        if (result?.status) {
          setMessages((prev) => applyPolledRunStatus(prev, result, conversationId));
        }
        if (result?.status === 'Queued' || result?.status === 'Started') {
          // Still going: hide the hint and re-arm it for another 10 minutes.
          startedAtRef.current.set(runId, Date.now());
          setStalledRuns((prev) => {
            const next = new Set(prev);
            next.delete(runId);
            return next;
          });
          setRestartTick((n) => n + 1);
        }
      } catch (error) {
        console.error('Error checking agent run status:', error);
      }
    },
    [conversationId, setMessages]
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

  return { stalledRuns, checkStatus };
}
