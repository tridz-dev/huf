import { useCallback, useRef, type Dispatch, type SetStateAction } from 'react';
import type { ApprovalEvent } from '@/hooks/useChatSocket';
import type { ToolConfirmation } from '@/services/toolConfirmation/toolConfirmationApi';
import { confirmationFromEvent, watchApprovalOutcome } from './hubApprovals';

interface Options {
  conversationId: string | undefined;
  setConfirmations: Dispatch<SetStateAction<Record<string, ToolConfirmation>>>;
  /** Saved messages of the conversation, as text. */
  fetchContents: (conversationId: string) => Promise<string[]>;
  /** Re-read the saved messages into the view (the recorded outcome replaces the stale request). */
  reload: (conversationId: string) => Promise<void>;
}

/**
 * Keeps approval cards on the Hub home page live: the socket events `approval-requested` / `approval-resolved`
 * update the card, and a decision starts a fallback that looks for the recorded outcome in the saved messages.
 */
export function useHubApprovals({ conversationId, setConfirmations, fetchContents, reload }: Options) {
  const settled = useRef(new Set<string>());
  const idRef = useRef(conversationId);
  idRef.current = conversationId;

  const upsert = useCallback((c: ToolConfirmation) => setConfirmations((prev) => ({ ...prev, [c.id]: c })), [setConfirmations]);

  const onApproval = useCallback((event: ApprovalEvent) => {
    const current = idRef.current;
    if (event.conversation_id && current && event.conversation_id !== current) return;
    const c = confirmationFromEvent(event);
    if (c) upsert(c);
    if (c && event.type === 'approval-resolved') {
      settled.current.add(c.id);
      if (current) void reload(current).catch(() => undefined);
    }
  }, [upsert, reload]);

  const onDecided = useCallback(async (c: ToolConfirmation) => {
    const current = idRef.current;
    if (!current) return;
    if (c.state !== 'approved') { await reload(current).catch(() => undefined); return; }
    const done = await watchApprovalOutcome({ id: c.id, fetchContents: () => fetchContents(current), isSettled: () => settled.current.has(c.id) });
    if (!done) return;
    settled.current.add(c.id);
    upsert({ ...c, state: done.state, outcome: done.outcome });
    await reload(current).catch(() => undefined);
  }, [fetchContents, reload, upsert]);

  return { onApproval, onDecided };
}
