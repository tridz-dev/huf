import { useCallback, useEffect, useState } from 'react';
import { getConversation } from '@/services/chatApi';
import { gateFromError, type GateState } from './conversationGate';

export const CONVERSATION_STATUS_EVENT = 'huf:conversation-status-changed';

export interface ConversationStatusDetail {
  conversationId: string;
  status: string;
}

/**
 * Resolves whether the open conversation exists, is accessible and what its
 * lifecycle status is. Re-runs on reload requests and follows status changes
 * made from the header menu or the banner.
 */
export function useConversationGate(chatId: string | null): { gate: GateState; reload: () => void } {
  const [gate, setGate] = useState<GateState>({ kind: 'ok', status: 'Active' });
  const [nonce, setNonce] = useState(0);
  const reload = useCallback(() => setNonce((n) => n + 1), []);

  useEffect(() => {
    if (!chatId) {
      setGate({ kind: 'ok', status: 'Active' });
      return;
    }
    let cancelled = false;
    setGate({ kind: 'loading' });
    getConversation(chatId)
      .then((doc) => {
        if (cancelled) return;
        setGate(doc ? { kind: 'ok', status: (doc as { status?: string }).status ?? 'Active' } : { kind: 'notfound' });
      })
      .catch((error) => {
        if (!cancelled) setGate(gateFromError(error));
      });
    return () => {
      cancelled = true;
    };
  }, [chatId, nonce]);

  useEffect(() => {
    const onChange = (event: Event) => {
      const detail = (event as CustomEvent<ConversationStatusDetail>).detail;
      if (detail?.conversationId === chatId) setGate({ kind: 'ok', status: detail.status });
    };
    window.addEventListener(CONVERSATION_STATUS_EVENT, onChange);
    return () => window.removeEventListener(CONVERSATION_STATUS_EVENT, onChange);
  }, [chatId]);

  return { gate, reload };
}
