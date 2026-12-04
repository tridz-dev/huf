import { useCallback, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import { useChatSocket, type ApprovalEvent, type ToolCallEvent } from '@/hooks/useChatSocket';
import { liveToolResult, mergeToolResults } from './hubLive';
import type { HubMessage } from './hubTurn';

/**
 * Live flow-builder cards on the Hub home page: listens to the conversation's socket events (the same ones the
 * chat page uses) and puts each finished tool result that is a card onto the reply being streamed.
 */
export function useHubLiveToolResults(
  conversationId: string | undefined,
  streamingKey: MutableRefObject<string | null>,
  setMessages: Dispatch<SetStateAction<HubMessage[]>>,
  onApproval?: (event: ApprovalEvent) => void,
) {
  const [liveConversationId, setLiveConversationId] = useState<string | null>(null);
  const byCall = useRef(new Map<string, string>());

  const onToolUpdate = useCallback((event: ToolCallEvent) => {
    const raw = liveToolResult(event);
    const key = streamingKey.current;
    if (!raw || !key) return;
    byCall.current.set(event.tool_call_id, raw);
    const results = [...byCall.current.values()];
    setMessages((prev) => prev.map((m) => (m._key === key ? { ...m, toolResults: mergeToolResults(m.toolResults, results) } : m)));
  }, [streamingKey, setMessages]);

  useChatSocket({ conversationId: conversationId ?? liveConversationId ?? null, onToolUpdate, onApproval });

  return {
    /** Call when a turn starts: forget the previous turn's results. */
    startTurn: () => { byCall.current = new Map(); },
    /** Pass to `sendMessage`: a new conversation's id is only known once its run starts. */
    onRunStarted: (info: { conversationId?: string }) => { if (info.conversationId) setLiveConversationId(info.conversationId); },
  };
}
