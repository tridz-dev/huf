import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { cn } from '@/lib/utils';
import { getConversation, hostFromConversation, type ChatListItem } from '@/services/chatApi';
import { getAgent } from '@/services/agentApi';
import { getProject, getPinnedConversations } from '@/services/projectApi';
import { ChatRailToolbar } from './ChatRailToolbar';
import { ChatRailNav } from './ChatRailNav';
import { ChatRailFilter } from './ChatRailFilter';
import { ChatRailHistory } from './ChatRailHistory';
import { ChatRailFooter } from './ChatRailFooter';
import { ForkConversationDialog } from '../ForkConversationDialog';
import type { ConversationTitleRef } from '../ConversationTitle';
import {
  type ConversationTitleUpdatedDetail,
  useConversationTitleSwitchFallback,
} from '../useConversationTitleFallback';
import type { ChatRailScope } from './chatRailScope';

export interface ChatRailProps {
  onToggleRail: () => void;
  className?: string;
}

// Matches the (not-yet-routed) /chat/projects/:projectId project landing
// page. Kept separate from the static /chat/projects list route, which has
// no trailing segment and stays in global scope.
const PROJECT_ROUTE_PATTERN = /^\/chat\/projects\/([^/]+)$/;

export function ChatRail({ onToggleRail, className }: ChatRailProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const { chatId: routeChatId } = useParams<{ chatId?: string }>();
  const selectedChatId = routeChatId && routeChatId !== 'new' ? routeChatId : null;

  const [animatingConversationId, setAnimatingConversationId] = useState<string | null>(null);
  const [selectedConversationTitle, setSelectedConversationTitle] = useState<string | null>(null);
  const [selectedConversationProject, setSelectedConversationProject] = useState<string | null>(null);
  const [selectedAutonamingEnabled, setSelectedAutonamingEnabled] = useState(false);

  // Fork dialog state
  const [forkDialogOpen, setForkDialogOpen] = useState(false);
  const [forkDialogConversationId, setForkDialogConversationId] = useState<string | null>(null);
  const [forkDialogTitle, setForkDialogTitle] = useState<string>('');
  const [forkDialogAgentName, setForkDialogAgentName] = useState<string>('');

  // Rail filter: debounced title search + agent filter (server-side, via useChatList).
  const [search, setSearch] = useState('');
  const [agentFilter, setAgentFilter] = useState('');
  const [knownAgents, setKnownAgents] = useState<string[]>([]);
  const handleAgentsSeen = useCallback((seen: string[]) => {
    setKnownAgents((prev) => {
      const next = Array.from(new Set([...prev, ...seen])).sort((a, b) => a.localeCompare(b));
      return next.length === prev.length ? prev : next;
    });
  }, []);

  // Ref map to store refs for each conversation title
  const titleRefs = useRef<Map<string, ConversationTitleRef>>(new Map());

  // Ref to store the addItem function from ChatRailHistory
  const addItemRef = useRef<((item: ChatListItem) => void) | null>(null);

  // Stable identity: ChatRailHistory lists this in an effect's deps, so an
  // inline arrow would re-run that effect on every render of the rail.
  const handleAddItemReady = useCallback((addItem: (item: ChatListItem) => void) => {
    addItemRef.current = addItem;
  }, []);

  const handleRename = useCallback((conversationId: string) => {
    const titleRef = titleRefs.current.get(conversationId);
    if (titleRef) {
      titleRef.activateInput();
    }
  }, []);

  const handleFork = useCallback((conversationId: string, title: string, agentName: string) => {
    setForkDialogConversationId(conversationId);
    setForkDialogTitle(title || 'Untitled Chat');
    setForkDialogAgentName(agentName);
    setForkDialogOpen(true);
  }, []);

  const handleForked = useCallback((newConversationId: string, agentName: string) => {
    navigate(`/chat/${newConversationId}`);
    window.dispatchEvent(
      new CustomEvent('huf:conversation-created', {
        detail: { conversationId: newConversationId, agentName },
      })
    );
  }, [navigate]);

  useEffect(() => {
    if (!selectedChatId) {
      setSelectedConversationTitle(null);
      setSelectedConversationProject(null);
      setSelectedAutonamingEnabled(false);
      return;
    }

    let cancelled = false;
    const conversationId = selectedChatId;

    async function loadSelectedConversation() {
      try {
        const conversationDoc = await getConversation(conversationId);
        if (cancelled || !conversationDoc) return;

        setSelectedConversationTitle(conversationDoc.title ?? null);
        setSelectedConversationProject(conversationDoc.project ?? null);

        if (conversationDoc.agent) {
          const agentData = await getAgent(conversationDoc.agent);
          if (!cancelled) {
            setSelectedAutonamingEnabled(agentData.autonaming_of_conversation_title !== 0);
          }
        }
      } catch (error) {
        console.error('Error loading selected conversation:', error);
      }
    }

    void loadSelectedConversation();

    return () => {
      cancelled = true;
    };
  }, [selectedChatId]);

  // Sidebar scope, derived from the route alone (never separate client
  // state, so it can't drift): the /chat/projects/:projectId landing page
  // scopes directly, and /chat/:conversationId scopes via that
  // conversation's `project` field once it loads.
  const directProjectId = useMemo(() => {
    const match = PROJECT_ROUTE_PATTERN.exec(location.pathname);
    return match ? decodeURIComponent(match[1]) : null;
  }, [location.pathname]);

  const effectiveProjectId = directProjectId ?? (selectedChatId ? selectedConversationProject : null);

  const [scope, setScope] = useState<ChatRailScope>({ kind: 'global' });

  useEffect(() => {
    if (!effectiveProjectId) {
      setScope({ kind: 'global' });
      return;
    }

    let cancelled = false;
    const projectId = effectiveProjectId;

    async function loadProjectScope() {
      try {
        const project = await getProject(projectId);
        if (cancelled) return;
        setScope(
          project
            ? {
                kind: 'project',
                projectId: project.name,
                projectName: project.project_name,
                archived: project.status === 'Archived',
              }
            : { kind: 'global' }
        );
      } catch {
        // Unknown or unreadable project: keep the rail usable in global scope.
        if (!cancelled) setScope({ kind: 'global' });
      }
    }

    void loadProjectScope();

    return () => {
      cancelled = true;
    };
  }, [effectiveProjectId]);

  const scopeProjectId = scope.kind === 'project' ? scope.projectId : undefined;

  // Pinned conversations for the current scope - unfiltered globally, or
  // scoped to the active project's pins when the rail is project-scoped.
  const [pinnedChats, setPinnedChats] = useState<ChatListItem[]>([]);

  // Bumped whenever a row's menu pins/unpins a conversation, so the
  // pinned-chats fetch effect below re-runs even though scopeProjectId
  // hasn't changed.
  const [pinVersion, setPinVersion] = useState(0);

  const handlePinChange = useCallback(() => {
    setPinVersion((version) => version + 1);
  }, []);

  // Archive / trash / delete removes the row from Recents (handled by the
  // history list) and may remove a pin; if the open chat left the list, go to
  // a fresh chat rather than leaving the user on a hidden conversation.
  const handleStatusChange = useCallback(
    (conversationId: string, status: string) => {
      setPinVersion((version) => version + 1);
      if (conversationId === selectedChatId && status !== 'Active') {
        navigate('/chat/new');
      }
    },
    [selectedChatId, navigate]
  );

  // The header menu and the trashed/archived banner change status outside the
  // rail's own menus; treat those like a row-menu status change.
  useEffect(() => {
    const onStatus = (event: Event) => {
      const detail = (event as CustomEvent<{ conversationId: string; status: string }>).detail;
      if (detail) handleStatusChange(detail.conversationId, detail.status);
    };
    window.addEventListener('huf:conversation-status-changed', onStatus);
    return () => window.removeEventListener('huf:conversation-status-changed', onStatus);
  }, [handleStatusChange]);

  useEffect(() => {
    let cancelled = false;

    async function loadPinnedChats() {
      let pins: Awaited<ReturnType<typeof getPinnedConversations>>;
      try {
        pins = await getPinnedConversations(scopeProjectId);
      } catch {
        if (!cancelled) setPinnedChats([]);
        return;
      }
      if (cancelled) return;
      setPinnedChats(
        pins.map((pin) => ({
          id: pin.name,
          title: pin.title || 'Untitled Chat',
          agent: pin.agent || '',
          timestamp: pin.last_activity,
          project: pin.project,
        }))
      );
    }

    void loadPinnedChats();

    return () => {
      cancelled = true;
    };
  }, [scopeProjectId, pinVersion]);

  useConversationTitleSwitchFallback({
    conversationId: selectedChatId,
    currentTitle: selectedConversationTitle,
    autonamingEnabled: selectedAutonamingEnabled,
  });

  const applyTitleUpdate = useCallback(async (detail: ConversationTitleUpdatedDetail) => {
    const { conversationId, title, animate } = detail;

    if (animate && conversationId === selectedChatId) {
      setAnimatingConversationId(conversationId);
      const duration = Math.max(title.length * 35 + 200, 500);
      window.setTimeout(() => {
        setAnimatingConversationId((current) => (current === conversationId ? null : current));
      }, duration);
    }

    if (conversationId === selectedChatId) {
      setSelectedConversationTitle(title);
    }

    // Keep a pinned row's label in step with the rename as well.
    setPinnedChats((prev) =>
      prev.map((chat) => (chat.id === conversationId ? { ...chat, title } : chat))
    );

    try {
      const conversationDoc = await getConversation(conversationId);
      if (!conversationDoc) return;

      const conversationItem: ChatListItem = {
        id: conversationId,
        title,
        project: conversationDoc.project ?? undefined,
        agent: conversationDoc.agent || '',
        timestamp: conversationDoc.last_activity || conversationDoc.modified,
        host: hostFromConversation(conversationDoc),
      };

      addItemRef.current?.(conversationItem);
    } catch (error) {
      console.error('Error updating conversation title in list:', error);
    }
  }, [selectedChatId]);

  useEffect(() => {
    const handleTitleUpdated = (event: Event) => {
      const customEvent = event as CustomEvent<ConversationTitleUpdatedDetail>;
      void applyTitleUpdate(customEvent.detail);
    };

    window.addEventListener('huf:conversation-title-updated', handleTitleUpdated);
    return () => {
      window.removeEventListener('huf:conversation-title-updated', handleTitleUpdated);
    };
  }, [applyTitleUpdate]);

  // Both this rail (handleForked, above) and ChatPageV2 (on first-message conversation
  // creation) dispatch huf:conversation-created. Without this listener a brand-new or
  // forked conversation never appears in Recents until a full page reload, since
  // ChatRailHistory mounts with refreshOnRouteChange: false.
  const applyConversationCreated = useCallback(
    async (detail: { conversationId: string; agentName?: string }) => {
      const { conversationId, agentName } = detail;

      try {
        const conversationDoc = await getConversation(conversationId);
        if (!conversationDoc) return;

        const conversationItem: ChatListItem = {
          id: conversationId,
          title: conversationDoc.title || 'Untitled Chat',
          agent: conversationDoc.agent || agentName || '',
          timestamp: conversationDoc.last_activity || conversationDoc.modified,
          host: hostFromConversation(conversationDoc),
        };

        addItemRef.current?.(conversationItem);
      } catch (error) {
        console.error('Error adding new conversation to list:', error);
      }
    },
    []
  );

  useEffect(() => {
    const handleConversationCreated = (event: Event) => {
      const customEvent = event as CustomEvent<{ conversationId: string; agentName?: string }>;
      void applyConversationCreated(customEvent.detail);
    };

    window.addEventListener('huf:conversation-created', handleConversationCreated);
    return () => {
      window.removeEventListener('huf:conversation-created', handleConversationCreated);
    };
  }, [applyConversationCreated]);

  // The header's overflow menu cannot reach handleRename (and the row's
  // ConversationTitle ref) directly, so it dispatches this event instead.
  useEffect(() => {
    const handleRenameRequest = (event: Event) => {
      const customEvent = event as CustomEvent<{ conversationId: string }>;
      handleRename(customEvent.detail.conversationId);
    };

    window.addEventListener('huf:conversation-rename-request', handleRenameRequest);
    return () => {
      window.removeEventListener('huf:conversation-rename-request', handleRenameRequest);
    };
  }, [handleRename]);

  return (
    <>
      <aside aria-label="Conversation history" className={cn('flex h-full flex-none flex-col border-r border-line bg-paper', className ?? 'w-chat-rail')}>
        <ChatRailToolbar onToggleRail={onToggleRail} scope={scope} />
        <ChatRailNav scope={scope} />
        <ChatRailFilter
          onSearchChange={setSearch}
          agent={agentFilter}
          agents={agentFilter && !knownAgents.includes(agentFilter) ? [...knownAgents, agentFilter] : knownAgents}
          onAgentChange={setAgentFilter}
        />
        <ChatRailHistory
          selectedChatId={selectedChatId}
          pinnedChats={pinnedChats}
          project={scopeProjectId}
          search={search || undefined}
          agent={agentFilter || undefined}
          onAgentsSeen={handleAgentsSeen}
          onRename={handleRename}
          onFork={handleFork}
          titleRefs={titleRefs}
          animatingConversationId={animatingConversationId}
          onAddItemReady={handleAddItemReady}
          onPinChange={handlePinChange}
          onStatusChange={handleStatusChange}
        />
        <ChatRailFooter />
      </aside>
      <ForkConversationDialog
        conversationId={forkDialogConversationId || ''}
        conversationTitle={forkDialogTitle}
        agentName={forkDialogAgentName}
        open={forkDialogOpen}
        onOpenChange={setForkDialogOpen}
        onForked={handleForked}
      />
    </>
  );
}
