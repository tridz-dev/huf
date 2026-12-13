import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';
import { getConversations, HISTORY_CHANNELS, type ChatListItem } from '../chatApi';

export type ConversationStatus = 'Active' | 'Archived' | 'Trashed';

/** Move a conversation between Active / Archived / Trashed (server enforces the agent retention policy). */
export async function setConversationStatus(conversation: string, status: ConversationStatus): Promise<void> {
  try {
    await call.post('huf.ai.agent.chat.set_conversation_status', { conversation, status });
  } catch (error) {
    handleFrappeError(error, 'Error updating conversation');
  }
}

/** Permanently delete a conversation. Fails unless the agent's retention policy allows it. */
export async function hardDeleteConversation(conversation: string): Promise<void> {
  try {
    await call.post('huf.ai.agent.chat.hard_delete_conversation', { conversation });
  } catch (error) {
    handleFrappeError(error, 'Error deleting conversation');
  }
}

/** Conversations currently in the given non-active status (for the Trash / Archive views). */
export async function listConversationsByStatus(status: 'Archived' | 'Trashed'): Promise<ChatListItem[]> {
  const res = await getConversations({
    limit: 100,
    filters: [
      ['channel', 'in', HISTORY_CHANNELS],
      ['status', '=', status],
    ] as never,
  });
  return res.data;
}
