import { useEffect, useMemo } from 'react';
import { useLocation } from 'react-router-dom';
import {
  getConversations,
  HISTORY_CHANNELS,
  type ChatListItem,
  type ConversationListParams,
} from '@/services/chatApi';
import { formatTimeAgo } from '@/utils/time';
import { useInfiniteScroll } from '@/hooks/useInfiniteScroll';

type Chat = ChatListItem;

/** Statuses that must never show in Recents (Hidden/Archived/Trashed/Deleted). */
export const INACTIVE_CONVERSATION_STATUSES = ['Hidden', 'Archived', 'Trashed', 'Deleted'];

export function buildChatListFilters({ project, agent }: { project?: string; agent?: string }) {
  return [
    ['channel', 'in', HISTORY_CHANNELS],
    ['status', 'not in', INACTIVE_CONVERSATION_STATUSES],
    ...(project ? [['project', '=', project]] : []),
    ...(agent ? [['agent', '=', agent]] : []),
  ] as ConversationListParams['filters'];
}

interface UseChatListOptions {
  refreshKey?: number;
  refreshOnRouteChange?: boolean;
  enabled?: boolean;
  /**
   * When set, scopes the chat list to conversations belonging to this HUF
   * Project. Omit (undefined) to keep the existing global/unscoped behavior.
   * Changing this value resets pagination and reloads from the first page.
   */
  project?: string;
  /** When set, scopes the chat list to conversations belonging to this agent. */
  agent?: string;
}

export function useChatList(options: UseChatListOptions = {}) {
  const { refreshKey, refreshOnRouteChange = false, enabled = true, project, agent } = options;
  const location = useLocation();

  // Memoized so identity only changes when the active scope actually changes -
  // useInfiniteScroll resets pagination whenever initialParams changes.
  const initialParams = useMemo(
    () => ({
      filters: buildChatListFilters({ project, agent }),
    }),
    [agent, project]
  );

  const {
    items: chats,
    initialLoading,
    loadingMore,
    hasMore,
    error,
    sentinelRef,
    scrollRef,
    reset,
    addItem,
  } = useInfiniteScroll<ConversationListParams, Chat>({
    fetchFn: async (params) => {
      const response = await getConversations(params);
      return {
        data: response.data.map((conv) => ({
          ...conv,
          timestampLabel: conv.timestamp ? formatTimeAgo(conv.timestamp) : undefined,
        })),
        hasMore: response.hasMore,
        total: response.total,
      };
    },
    pageSize: 20,
    initialParams,
    enabled, // Pass through enabled option
  });

  // Refresh when refreshKey changes (for ChatList component)
  useEffect(() => {
    if (typeof refreshKey !== 'undefined') {
      reset();
    }
  }, [refreshKey, reset]);

  // Refresh when route changes (for the chat rail's history list)
  useEffect(() => {
    if (refreshOnRouteChange) {
      reset();
    }
  }, [location.pathname, refreshOnRouteChange, reset]);

  return {
    chats,
    initialLoading,
    loadingMore,
    hasMore,
    error,
    sentinelRef,
    scrollRef,
    addItem,
    /** Re-fetches from the first page - e.g. after a conversation is moved
     * in/out of the Project this list is scoped to. */
    refresh: reset,
  };
}
