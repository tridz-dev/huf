import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight, MessageSquare, Mic } from 'lucide-react';
import { cn } from '@/lib/utils';
import { getConversation, hostFromConversation, type ChatListItem } from '@/services/chatApi';
import { useCoarsePointer } from './useCoarsePointer';
import { Portal as TooltipPortal } from '@radix-ui/react-tooltip';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '../../ui/tooltip';
import { useLocalStorageBoolean } from '@/hooks/useLocalStorageBoolean';
import { Skeleton } from '../../ui/skeleton';
import { useChatList } from '../useChatList';
import ConversationTitle, { type ConversationTitleRef } from '../ConversationTitle';
import ConversationMenu from '../ConversationMenu';
import { partitionRailChats } from './railLists';
import { DesktopHostBadge } from '../desktop/DesktopHostBadge';
import { isPlaceholderTitle } from '../shell/placeholderTitle';
import { usePlaceholderSnippet } from '../shell/usePlaceholderSnippet';

// Rail rows are matched by attribute, not href: the router basename (/huf) makes hrefs app-prefixed.
export const RAIL_ROW_SELECTOR = 'a[data-rail-row]';

/** Short "Dec 4, 18:54" form of a Frappe timestamp; falls back to the conversation id when there is none. */
export function disambiguator(chat: Pick<ChatListItem, 'id' | 'timestamp'>): string {
  const when = chat.timestamp ? new Date(chat.timestamp.replace(' ', 'T')) : null;
  if (!when || Number.isNaN(when.getTime())) return `#${chat.id.slice(0, 6)}`;
  return when.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

/** Titles shown by more than one listed conversation (untitled ones are already one label). */
export function duplicateTitles(chats: Array<Pick<ChatListItem, 'title'>>): Set<string> {
  const seen = new Set<string>();
  const dup = new Set<string>();
  for (const { title } of chats) {
    if (isPlaceholderTitle(title)) continue;
    if (seen.has(title)) dup.add(title);
    seen.add(title);
  }
  return dup;
}

export interface ChatRailHistoryProps {
  selectedChatId: string | null;
  pinnedChats?: ChatListItem[];
  /**
   * When set, scopes Recents to this HUF Project (passed through to
   * useChatList) and switches the collapse-state localStorage keys to the
   * project-scoped variant. Omit for the global/unscoped rail.
   */
  project?: string;
  /** Debounced title search and agent filter (both applied server-side to Recents). */
  search?: string;
  agent?: string;
  /** Reports agents seen in loaded rows, to populate the agent filter. */
  onAgentsSeen?: (agents: string[]) => void;
  onRename: (conversationId: string) => void;
  onFork: (conversationId: string, title: string, agentName: string) => void;
  titleRefs: React.MutableRefObject<Map<string, ConversationTitleRef>>;
  animatingConversationId?: string | null;
  onAddItemReady?: (addItem: (item: ChatListItem) => void) => void;
  /** Fired after a conversation is pinned/unpinned from a row's menu, so the
   * caller (ChatRail) can refetch the Pinned section for this scope. */
  onPinChange?: (conversationId: string, isPinned: boolean) => void;
  /** Fired after a row's menu archives / trashes / restores / deletes a conversation. */
  onStatusChange?: (conversationId: string, status: string) => void;
}

interface ConversationRowProps {
  chat: ChatListItem;
  isSelected: boolean;
  isPinned: boolean;
  /** Shown beside the title when another listed conversation has the same one. */
  hint?: string;
  /** Agent label policy: false when the list is a single agent (label would be redundant). */
  showAgent: boolean;
  /** Touch layout (no hover): the agent sits permanently under the title, 44px rows. */
  isMobile: boolean;
  onRename: (conversationId: string) => void;
  onFork: (conversationId: string, title: string, agentName: string) => void;
  titleRefs: React.MutableRefObject<Map<string, ConversationTitleRef>>;
  animatingConversationId?: string | null;
  onProjectChange?: (conversationId: string, project: string | null) => void;
  onPinChange?: (conversationId: string, isPinned: boolean) => void;
  onStatusChange?: (conversationId: string, status: string) => void;
}

function ConversationRow({
  chat,
  isSelected,
  isPinned,
  hint,
  showAgent,
  isMobile,
  onRename,
  onFork,
  titleRefs,
  animatingConversationId,
  onProjectChange,
  onPinChange,
  onStatusChange,
}: ConversationRowProps) {
  const RowIcon = chat.isVoice ? Mic : MessageSquare;
  const snippet = usePlaceholderSnippet(chat.id, chat.title);
  const placeholder = isPlaceholderTitle(chat.title);
  const label = placeholder ? snippet ?? 'New chat' : chat.title;
  const hasAgent = showAgent && !!chat.agent;
  const [tipOpen, setTipOpen] = useState(false);
  const [renaming, setRenaming] = useState(false);
  return (
    <ConversationMenu
      conversationId={chat.id}
      isPinned={isPinned}
      currentProject={chat.project ?? null}
      onRename={() => onRename(chat.id)}
      onFork={() => onFork(chat.id, chat.title, chat.agent)}
      onProjectChange={onProjectChange}
      onPinChange={onPinChange}
      onStatusChange={onStatusChange}
    >
      <Tooltip open={tipOpen && !renaming && !isMobile} onOpenChange={setTipOpen}>
       <TooltipTrigger asChild>
      <Link
        to={`/chat/${chat.id}`}
        onFocusCapture={(e) => { if ((e.target as HTMLElement).tagName === 'INPUT') setRenaming(true); }}
        onBlurCapture={(e) => { if ((e.target as HTMLElement).tagName === 'INPUT') setRenaming(false); }}
        data-rail-row=""
        onClick={(e) => {
          // Only prevent navigation if the click is directly on a menu item
          // Check if the event originated from within the context menu portal
          const target = e.target as HTMLElement;
          const isFromMenu = target.closest('[data-radix-portal]') ||
                            target.closest('[role="menuitem"]') ||
                            e.nativeEvent.composedPath?.().some((el) =>
                              (el as HTMLElement | null)?.getAttribute?.('role') === 'menuitem'
                            );
          if (isFromMenu) {
            e.preventDefault();
            e.stopPropagation();
          }
        }}
        onKeyDown={(e) => {
          if (e.key === 'F2') {
            e.preventDefault();
            titleRefs.current.get(chat.id)?.activateInput();
            return;
          }
          // Keyboard route to the row menu (ContextMenu key / Shift+F10).
          if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
            e.preventDefault();
            const rect = e.currentTarget.getBoundingClientRect();
            e.currentTarget.dispatchEvent(
              new MouseEvent('contextmenu', {
                bubbles: true,
                cancelable: true,
                clientX: rect.left + 24,
                clientY: rect.bottom - 4,
              })
            );
          }
        }}
        className={cn(
          'group flex items-center gap-[9px] rounded-chat-row px-2 text-chat-ui transition-colors',
          isMobile ? 'min-h-[44px] py-1' : 'h-chat-row',
          isSelected ? 'bg-chat-row-selected' : 'hover:bg-chat-row-hover'
        )}
      >
        <RowIcon
          aria-label={chat.isVoice ? 'Voice call' : undefined}
          className={cn('h-[15px] w-[15px] shrink-0', isSelected ? 'text-steel' : 'text-steel-soft')}
        />
        <div className="min-w-0 flex-1">
          <ConversationTitle
            ref={(el) => {
              if (el) titleRefs.current.set(chat.id, el);
              else titleRefs.current.delete(chat.id);
            }}
            variant="recents_list"
            value={label}
            tabStop={false}
            conversationId={chat.id}
            animate={animatingConversationId === chat.id}
            className={cn('min-w-0 flex-1 truncate', placeholder && !snippet && 'italic text-steel-soft')}
          />
          {hasAgent && (
            <span
              data-testid={`chat-row-agent-${chat.id}`}
              className={cn('block truncate text-micro text-steel-soft', !isMobile && 'sr-only')}
            >
              {chat.agent}
            </span>
          )}
        </div>
        {hint ? (
          <span className="flex-none text-meta text-steel-soft" data-testid={`chat-row-hint-${chat.id}`}>{hint}</span>
        ) : null}
        {chat.host && <DesktopHostBadge host={chat.host} compact className="flex-none" />}
      </Link>
       </TooltipTrigger>
       <TooltipPortal>
       <TooltipContent
         side="bottom"
         align="start"
         alignOffset={24}
         collisionPadding={8}
         data-testid={`chat-row-tip-${chat.id}`}
         className="pointer-events-none max-w-[16rem] bg-chat-row-hover px-2 py-1 text-chat-ui text-ink shadow-sm"
       >
         <div className="line-clamp-2 break-words">{label}</div>
         {hasAgent && <div className="truncate text-micro text-steel-soft">{chat.agent}</div>}
       </TooltipContent>
       </TooltipPortal>
      </Tooltip>
    </ConversationMenu>
  );
}

interface SectionHeaderProps {
  label: string;
  expanded: boolean;
  onToggle: () => void;
  className?: string;
}

// Shared collapse toggle for the Pinned and Recents section labels. A plain
// button rather than a details/summary pair, so it keeps the same 6px-tall
// label row the rail already used before either section was collapsible.
function SectionHeader({ label, expanded, onToggle, className }: SectionHeaderProps) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={expanded}
      className={cn(
        'flex h-6 flex-none items-center gap-1 rounded-chat-row px-2 text-meta text-steel-soft transition-colors hover:text-ink',
        className
      )}
    >
      <ChevronRight className={cn('h-3 w-3 shrink-0 transition-transform', expanded && 'rotate-90')} />
      {label}
    </button>
  );
}

export function ChatRailHistory({
  selectedChatId,
  pinnedChats = [],
  project,
  search,
  agent,
  onAgentsSeen,
  onRename,
  onFork,
  titleRefs,
  animatingConversationId,
  onAddItemReady,
  onPinChange,
  onStatusChange,
}: ChatRailHistoryProps) {
  const {
    chats,
    initialLoading,
    loadingMore,
    hasMore,
    error,
    sentinelRef,
    scrollRef,
    addItem,
    refresh,
  } = useChatList({ refreshOnRouteChange: false, project, search, agent });

  // A12: a conversation moved in/out of a Project (via ConversationMenu)
  // may enter or leave this list's scope - re-fetch from the first page
  // rather than trying to patch a single row in place.
  const handleProjectChange = () => {
    refresh();
  };

  // A conversation pinned/unpinned from a row's menu changes which section
  // it belongs in - refresh Recents immediately (so it re-partitions without
  // a reload) and let the caller know so it can refetch Pinned.
  const handlePinChange = (conversationId: string, isPinned: boolean) => {
    refresh();
    onPinChange?.(conversationId, isPinned);
  };

  // Archived / trashed / restored rows leave (or re-enter) Recents and Pinned.
  const handleStatusChange = (conversationId: string, status: string) => {
    refresh();
    onStatusChange?.(conversationId, status);
  };

  // Status changes made from the header menu / restore banner.
  useEffect(() => {
    const onStatus = () => refresh();
    window.addEventListener('huf:conversation-status-changed', onStatus);
    return () => window.removeEventListener('huf:conversation-status-changed', onStatus);
  }, [refresh]);

  const scrollContainerRef = useRef<HTMLDivElement>(null);

  // Point scrollRef at the rail's own scroll container so the infinite-scroll
  // sentinel observer attaches to the element that actually scrolls.
  useEffect(() => {
    if (scrollContainerRef.current) {
      scrollRef.current = scrollContainerRef.current;
    }
  }, [scrollRef]);

  useEffect(() => {
    if (addItem && onAddItemReady) {
      onAddItemReady(addItem);
    }
  }, [addItem, onAddItemReady]);


  // The list only asks for chat/voice channels, so a conversation opened by link or created by an
  // API/agent run (no channel) would be open yet missing from Recents. Add the open conversation
  // once the list has loaded, if it belongs in this rail's scope.
  const filtered = !!(search || agent);
  const checkedSelectedRef = useRef<string | null>(null);
  const selectedIdRef = useRef(selectedChatId);
  selectedIdRef.current = selectedChatId;
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  useEffect(() => {
    if (!selectedChatId || initialLoading || error || filtered) return;
    if (chats.some((chat) => chat.id === selectedChatId) || pinnedChats.some((chat) => chat.id === selectedChatId)) {
      checkedSelectedRef.current = null; // listed: look again if a refresh later drops it
      return;
    }
    if (checkedSelectedRef.current === selectedChatId) return;
    checkedSelectedRef.current = selectedChatId;
    void getConversation(selectedChatId)
      .then((doc) => {
        // Not cancelled on dependency changes: the list re-renders while this is in flight and a
        // cancelled lookup is never retried (the ref guard above). Only a changed selection or an
        // unmount discards the result.
        if (!mountedRef.current || selectedIdRef.current !== selectedChatId || !doc) return;
        if (project && doc.project !== project) return;
        addItem({
          id: selectedChatId,
          title: doc.title || 'Untitled Chat',
          agent: doc.agent || '',
          timestamp: doc.last_activity || doc.modified || undefined,
          project: doc.project || undefined,
          host: hostFromConversation(doc),
          isVoice: doc.channel === 'elevenlabs_voice' || doc.channel === 'realtime_voice',
        });
      })
      .catch(() => undefined);
  }, [selectedChatId, initialLoading, error, chats, pinnedChats, project, addItem]);

  // §19 collapse-state-persistence: Pinned/Recents each persist their
  // expand/collapse choice separately for the global vs. project-scoped
  // rail, so collapsing Recents globally doesn't also collapse it inside
  // every project.
  const scopeKey = project ? 'project' : 'global';
  const [pinnedExpanded, setPinnedExpanded] = useLocalStorageBoolean(
    `huf.sidebar.${scopeKey}.pinned.expanded`,
    true
  );
  const [recentsExpanded, setRecentsExpanded] = useLocalStorageBoolean(
    `huf.sidebar.${scopeKey}.recents.expanded`,
    true
  );

  // A conversation shown under Pinned must not also appear under Recents.
  const { pinned: visiblePinned, recents: recentChats } = useMemo(
    () => {
      const q = search?.toLowerCase();
      const pins = filtered
        ? pinnedChats.filter((c) => (!agent || c.agent === agent) && (!q || c.title.toLowerCase().includes(q)))
        : pinnedChats;
      return partitionRailChats(chats, pins);
    },
    [chats, pinnedChats, filtered, agent, search]
  );
  useEffect(() => {
    if (!onAgentsSeen) return;
    const seen = [...chats, ...pinnedChats].map((c) => c.agent).filter(Boolean);
    if (seen.length) onAgentsSeen(Array.from(new Set(seen)));
  }, [chats, pinnedChats, onAgentsSeen]);
  const hasPinned = visiblePinned.length > 0;

  const duplicates = useMemo(() => duplicateTitles([...visiblePinned, ...recentChats]), [visiblePinned, recentChats]);
  const isMobile = useCoarsePointer();
  // The rail has no agent filter/search/sort (only the project scope), so "filtered to one agent"
  // is derived: every listed row shares the same agent, making the label redundant.
  const showAgent = useMemo(
    () => !agent && new Set([...visiblePinned, ...recentChats].map((c) => c.agent).filter(Boolean)).size > 1,
    [visiblePinned, recentChats, agent],
  );
  const hintFor = (chat: ChatListItem) => (duplicates.has(chat.title) ? disambiguator(chat) : undefined);

  return (
    <TooltipProvider delayDuration={350} skipDelayDuration={150}>
    <div
      className="flex min-h-0 flex-1 flex-col overflow-hidden px-2"
      onKeyDown={(event) => {
        // One tab stop per row; Up/Down walk between rows.
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        const target = event.target as HTMLElement;
        if (!target.matches(RAIL_ROW_SELECTOR)) return;
        const rows = Array.from(event.currentTarget.querySelectorAll<HTMLAnchorElement>(RAIL_ROW_SELECTOR));
        const next = rows[rows.indexOf(target as HTMLAnchorElement) + (event.key === 'ArrowDown' ? 1 : -1)];
        if (next) {
          event.preventDefault();
          next.focus();
        }
      }}
    >
      {hasPinned && (
        <>
          <SectionHeader
            label="Pinned"
            expanded={pinnedExpanded}
            onToggle={() => setPinnedExpanded(!pinnedExpanded)}
          />
          {pinnedExpanded &&
            visiblePinned.map((chat) => (
              <ConversationRow
                key={chat.id}
                chat={chat}
                isSelected={selectedChatId === chat.id}
                isPinned
                hint={hintFor(chat)}
                showAgent={showAgent}
                isMobile={isMobile}
                onRename={onRename}
                onFork={onFork}
                titleRefs={titleRefs}
                animatingConversationId={animatingConversationId}
                onProjectChange={handleProjectChange}
                onPinChange={handlePinChange}
                onStatusChange={handleStatusChange}
              />
            ))}
        </>
      )}

      <SectionHeader
        label="Recents"
        expanded={recentsExpanded}
        onToggle={() => setRecentsExpanded(!recentsExpanded)}
        className={hasPinned ? 'mt-1.5' : undefined}
      />

      {recentsExpanded && (
        <div ref={scrollContainerRef} className="flex min-h-0 flex-1 flex-col overflow-y-auto" id="chat-rail-scroll">
          {error ? (
            <div role="alert" className="flex flex-col items-start gap-1.5 px-2 text-chat-ui text-destructive">
              <span>Could not load conversations</span>
              <button
                type="button"
                onClick={() => refresh()}
                className="rounded-chat-row px-1 text-chat-ui text-ink underline underline-offset-2 hover:bg-chat-row-hover"
              >
                Retry
              </button>
            </div>
          ) : initialLoading ? (
            Array.from({ length: 6 }).map((_, i) => (
              <div key={`chat-rail-skel-${i}`} className="flex h-chat-row items-center px-2">
                <Skeleton className="h-3 w-2/3" />
              </div>
            ))
          ) : recentChats.length === 0 ? (
            <div className="px-2 text-chat-ui text-steel-soft">{filtered ? 'No matching conversations' : 'No conversations yet'}</div>
          ) : (
            <>
              {recentChats.map((chat) => (
                <ConversationRow
                  key={chat.id}
                  chat={chat}
                  isSelected={selectedChatId === chat.id}
                  isPinned={false}
                  hint={hintFor(chat)}
                  showAgent={showAgent}
                  isMobile={isMobile}
                  onRename={onRename}
                  onFork={onFork}
                  titleRefs={titleRefs}
                  animatingConversationId={animatingConversationId}
                  onProjectChange={handleProjectChange}
                  onPinChange={handlePinChange}
                  onStatusChange={handleStatusChange}
                />
              ))}
              {hasMore && <div ref={sentinelRef} className="h-2 w-full opacity-0" aria-hidden="true" />}
              {loadingMore && (
                <div className="px-2 text-meta text-steel-soft">Loading more…</div>
              )}
            </>
          )}
        </div>
      )}
    </div>
    </TooltipProvider>
  );
}
