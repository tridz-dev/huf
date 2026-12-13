import type { ChatListItem } from '@/services/chatApi';

/**
 * Rail list partition. The rail shows every agent's conversations (the agent
 * is a label on the row, not a filter), within the current project scope.
 * A pinned conversation appears only under Pinned, never also in Recents.
 */
export function partitionRailChats(
  chats: ChatListItem[],
  pinnedChats: ChatListItem[]
): { pinned: ChatListItem[]; recents: ChatListItem[] } {
  const pinnedIds = new Set(pinnedChats.map((chat) => chat.id));
  const seen = new Set<string>();
  const recents = chats.filter((chat) => {
    if (pinnedIds.has(chat.id) || seen.has(chat.id)) return false;
    seen.add(chat.id);
    return true;
  });
  return { pinned: pinnedChats, recents };
}
