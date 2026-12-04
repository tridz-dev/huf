import { useEffect, useRef } from 'react';
import { useSocket } from '@/contexts/SocketContext';

/** Event published to the requesting user when an MCP capability approval is created. */
export const APPROVAL_REQUESTED_EVENT = 'huf:approval-requested';

/** Run `onEvent` whenever the server announces a new capability approval. Polling stays as the fallback. */
export function useApprovalRealtime(onEvent: () => unknown) {
  const socket = useSocket();
  const ref = useRef(onEvent);
  ref.current = onEvent;

  useEffect(() => {
    if (!socket) return;
    const handler = () => {
      try {
        void Promise.resolve(ref.current()).catch(() => undefined);
      } catch {
        /* the next poll catches up */
      }
    };
    socket.on(APPROVAL_REQUESTED_EVENT, handler);
    return () => {
      socket.off(APPROVAL_REQUESTED_EVENT, handler);
    };
  }, [socket]);
}
