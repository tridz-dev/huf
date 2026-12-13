import { useCallback, useEffect, useRef, useState } from 'react';
import type { MutableRefObject } from 'react';
import { toast } from 'sonner';
import { getConversationToolsEnabled, setConversationToolsEnabled } from '@/services/chatApi';

export interface ConversationTools {
  /** Tools are on for this conversation (default). Off = the run is built with no tools. */
  toolsEnabled: boolean;
  /** Always-current value for callbacks that must not re-create on toggle. */
  toolsEnabledRef: MutableRefObject<boolean>;
  toggleTools: () => Promise<void>;
  /** Persist "off" on a conversation that was created by a path that cannot carry the flag. */
  persistOffForCreated: (conversationId: string) => Promise<void>;
}

/**
 * Per-conversation tools switch for the composer. Before the first send of a
 * new chat the value is local (passed to the create call); once a conversation
 * exists it is read from and written to the server so it survives reloads.
 */
export function useConversationTools(
  chatId: string | null,
  newlyCreatedConversationIdRef: MutableRefObject<string | null>,
): ConversationTools {
  const [toolsEnabled, setToolsEnabledState] = useState(true);
  const toolsEnabledRef = useRef(true);
  const setEnabled = useCallback((value: boolean) => {
    toolsEnabledRef.current = value;
    setToolsEnabledState(value);
  }, []);

  const prevChatIdRef = useRef<string | null>(chatId);
  useEffect(() => {
    const prev = prevChatIdRef.current;
    prevChatIdRef.current = chatId;
    if (!chatId) {
      setEnabled(true); // a new chat starts with tools on
      return;
    }
    // null -> id for the conversation this composer just created: the local value is already right.
    if (!prev && chatId === newlyCreatedConversationIdRef.current) return;
    let cancelled = false;
    getConversationToolsEnabled(chatId)
      .then((value) => {
        if (!cancelled) setEnabled(value);
      })
      .catch(() => {
        if (!cancelled) setEnabled(true);
      });
    return () => {
      cancelled = true;
    };
  }, [chatId, newlyCreatedConversationIdRef, setEnabled]);

  const toggleTools = useCallback(async () => {
    const next = !toolsEnabledRef.current;
    setEnabled(next);
    if (!chatId) return; // new chat: applied when the conversation is created
    const res = await setConversationToolsEnabled(chatId, next).catch(() => null);
    if (!res?.success) {
      setEnabled(!next);
      toast.error('Could not change the tools setting');
    }
  }, [chatId, setEnabled]);

  const persistOffForCreated = useCallback(async (conversationId: string) => {
    if (toolsEnabledRef.current) return;
    const res = await setConversationToolsEnabled(conversationId, false).catch(() => null);
    if (!res?.success) toast.error('Tools could not be turned off for this chat');
  }, []);

  return { toolsEnabled, toolsEnabledRef, toggleTools, persistOffForCreated };
}
