// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChatListItem } from '@/services/chatApi';
import { ChatRailHistory } from './ChatRailHistory';

vi.mock('@/services/chatApi', () => ({ getConversation: vi.fn(), hostFromConversation: () => undefined }));
vi.mock('../ConversationTitle', () => ({ default: ({ value }: { value: string }) => <span>{value}</span> }));
vi.mock('../ConversationMenu', () => ({ default: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('../desktop/DesktopHostBadge', () => ({ DesktopHostBadge: () => null }));
let mobile = false;
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => mobile }));

let listed: ChatListItem[] = [];
vi.mock('../useChatList', () => ({
  useChatList: () => ({
    chats: listed, initialLoading: false, loadingMore: false, hasMore: false, error: null,
    sentinelRef: { current: null }, scrollRef: { current: null }, addItem: vi.fn(), refresh: vi.fn(),
  }),
}));

const item = (id: string, agent: string): ChatListItem => ({ id, title: `T ${id}`, agent });
const renderRail = () =>
  render(
    <MemoryRouter>
      <ChatRailHistory selectedChatId={null} onRename={vi.fn()} onFork={vi.fn()} titleRefs={{ current: new Map() }} />
    </MemoryRouter>,
  );

beforeEach(() => { mobile = false; listed = [item('c1', 'Alpha'), item('c2', 'Beta')]; });
afterEach(cleanup);

describe('rail row agent label', () => {
  it('is hidden by default on desktop and revealed on hover and keyboard focus via group classes', () => {
    renderRail();
    const label = screen.getByTestId('chat-row-agent-c1');
    expect(label.className).toContain('hidden');
    expect(label.className).toContain('group-hover:block');
    expect(label.className).toContain('group-focus-visible:block');
    expect(label.className).toContain('top-full');
    expect(label.textContent).toBe('Alpha');
  });

  it('is always visible beneath the title on mobile', () => {
    mobile = true;
    renderRail();
    const label = screen.getByTestId('chat-row-agent-c1');
    expect(label.className).not.toContain('hidden');
    expect(label.className).not.toContain('absolute');
  });

  it('is omitted when the list is a single agent', () => {
    listed = [item('c1', 'Alpha'), item('c2', 'Alpha')];
    renderRail();
    expect(screen.queryByTestId('chat-row-agent-c1')).toBeNull();
  });
});
