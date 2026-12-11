// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import { useCallback, useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChatListItem } from '@/services/chatApi';
import { getConversation } from '@/services/chatApi';
import { ChatRailHistory } from './ChatRailHistory';

vi.mock('@/services/chatApi', () => ({
  getConversation: vi.fn(),
  hostFromConversation: () => undefined,
}));
vi.mock('../ConversationTitle', () => ({ default: ({ value }: { value: string }) => <span>{value}</span> }));
vi.mock('../ConversationMenu', () => ({ default: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('../desktop/DesktopHostBadge', () => ({ DesktopHostBadge: () => null }));

let listed: ChatListItem[] = [];
vi.mock('../useChatList', () => ({
  useChatList: () => {
    const [chats, setChats] = useState<ChatListItem[]>(listed);
    const addItem = useCallback((item: ChatListItem) => setChats((prev) => [item, ...prev.filter((c) => c.id !== item.id)]), []);
    return {
      chats,
      initialLoading: false,
      loadingMore: false,
      hasMore: false,
      error: null,
      sentinelRef: { current: null },
      scrollRef: { current: null },
      addItem,
      refresh: vi.fn(),
    };
  },
}));

function renderRail(props: Partial<Parameters<typeof ChatRailHistory>[0]> = {}) {
  return render(
    <MemoryRouter>
      <ChatRailHistory
        selectedChatId="conv-open"
        onRename={vi.fn()}
        onFork={vi.fn()}
        titleRefs={{ current: new Map() }}
        {...props}
      />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  listed = [];
});

describe('Recents with an open conversation the channel filter excluded', () => {
  it('shows the open conversation instead of "No conversations yet"', async () => {
    vi.mocked(getConversation).mockResolvedValue({
      name: 'conv-open', title: 'QA decide tool trace', agent: 'QA Decision Agent', modified: '2026-12-04 10:00:00',
    } as never);
    renderRail();
    expect(await screen.findByText('QA decide tool trace')).toBeTruthy();
    expect(screen.queryByText('No conversations yet')).toBeNull();
    expect(getConversation).toHaveBeenCalledTimes(1);
  });

  it('still adds the conversation when the rail re-renders while the lookup is in flight', async () => {
    let resolve: (doc: never) => void = () => undefined;
    vi.mocked(getConversation).mockReturnValue(new Promise((r) => { resolve = r as never; }) as never);
    const ui = (pinned: ChatListItem[]) => (
      <MemoryRouter>
        <ChatRailHistory selectedChatId="conv-open" pinnedChats={pinned} onRename={vi.fn()} onFork={vi.fn()} titleRefs={{ current: new Map() }} />
      </MemoryRouter>
    );
    const { rerender } = render(ui([]));
    rerender(ui([]));
    resolve({ name: 'conv-open', title: 'Opened by API', agent: 'A', modified: '2026-12-04 10:00:00' } as never);
    expect(await screen.findByText('Opened by API')).toBeTruthy();
    expect(getConversation).toHaveBeenCalledTimes(1);
  });

  it('does not refetch an already listed conversation', () => {
    listed = [{ id: 'conv-open', title: 'Listed', agent: 'A' }];
    renderRail();
    expect(screen.getByText('Listed')).toBeTruthy();
    expect(getConversation).not.toHaveBeenCalled();
  });

  it('keeps a conversation of another project out of a project-scoped rail', async () => {
    vi.mocked(getConversation).mockResolvedValue({ name: 'conv-open', title: 'Elsewhere', agent: 'A', project: 'other' } as never);
    renderRail({ project: 'launch' });
    await waitFor(() => expect(getConversation).toHaveBeenCalled());
    expect(screen.queryByText('Elsewhere')).toBeNull();
    expect(screen.getByText('No conversations yet')).toBeTruthy();
  });
});
