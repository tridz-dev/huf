// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChatListItem } from '@/services/chatApi';
import { ChatRailHistory } from './ChatRailHistory';

vi.mock('@/services/chatApi', () => ({ getConversation: vi.fn(), hostFromConversation: () => undefined }));
vi.mock('../ConversationTitle', () => ({ default: ({ value }: { value: string }) => <span>{value}</span> }));
vi.mock('../ConversationMenu', () => ({ default: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('../desktop/DesktopHostBadge', () => ({ DesktopHostBadge: () => null }));
let mobile = false;
vi.mock('./useCoarsePointer', () => ({ useCoarsePointer: () => mobile }));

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

const rowLink = (title: string) => screen.getByText(title).closest('a') as HTMLElement;

describe('rail row agent label', () => {
  it('is not on the row at rest on desktop (screen-reader text only)', () => {
    renderRail();
    expect(screen.getByTestId('chat-row-agent-c1').className).toContain('sr-only');
    expect(screen.queryByTestId('chat-row-tip-c1')).toBeNull();
  });

  it('is revealed in a portalled tip on keyboard focus', async () => {
    renderRail();
    act(() => { fireEvent.focus(rowLink('T c1')); });
    const tip = await screen.findByTestId('chat-row-tip-c1');
    expect(tip.textContent).toContain('Alpha');
    expect(document.getElementById('chat-rail-scroll')?.contains(tip)).toBe(false);
  });

  it('is not revealed while the row title is being renamed', async () => {
    renderRail();
    const link = rowLink('T c1');
    const input = document.createElement('input');
    link.appendChild(input);
    act(() => { fireEvent.focus(input); });
    act(() => { fireEvent.focus(link); });
    expect(screen.queryByTestId('chat-row-tip-c1')).toBeNull();
  });

  it('is always visible beneath the title on touch, with 44px rows and no tip', () => {
    mobile = true;
    renderRail();
    const label = screen.getByTestId('chat-row-agent-c1');
    expect(label.className).not.toContain('sr-only');
    expect(rowLink('T c1').className).toContain('min-h-[44px]');
    act(() => { fireEvent.focus(rowLink('T c1')); });
    expect(screen.queryByTestId('chat-row-tip-c1')).toBeNull();
  });

  it('is omitted when the list is a single agent', () => {
    listed = [item('c1', 'Alpha'), item('c2', 'Alpha')];
    renderRail();
    expect(screen.queryByTestId('chat-row-agent-c1')).toBeNull();
  });
});

describe('rail filter pass-through', () => {
  it('applies the agent filter and hides the label for it', () => {
    render(
      <MemoryRouter>
        <ChatRailHistory selectedChatId={null} search="x" agent="Alpha" onRename={vi.fn()} onFork={vi.fn()} titleRefs={{ current: new Map() }} />
      </MemoryRouter>,
    );
    expect(screen.queryByTestId('chat-row-agent-c1')).toBeNull();
  });
});
