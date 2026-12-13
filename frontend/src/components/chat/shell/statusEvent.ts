export const CONVERSATION_STATUS_EVENT = 'huf:conversation-status-changed';

export interface ConversationStatusDetail {
  conversationId: string;
  status: string;
}
