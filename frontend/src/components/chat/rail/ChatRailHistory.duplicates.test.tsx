// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ChatListItem } from '@/services/chatApi';
import { ChatRailHistory, disambiguator, duplicateTitles } from './ChatRailHistory';

vi.mock('@/services/chatApi', () => ({ getConversation: vi.fn(), hostFromConversation: () => undefined }));
vi.mock('../ConversationTitle', () => ({ default: ({ value }: { value: string }) => <span>{value}</span> }));
vi.mock('../ConversationMenu', () => ({ default: ({ children }: { children: React.ReactNode }) => children }));
vi.mock('../desktop/DesktopHostBadge', () => ({ DesktopHostBadge: () => null }));

const item = (id: string, title: string, timestamp?: string): ChatListItem => ({ id, title, agent: 'a', timestamp });
let listed: ChatListItem[] = [];
vi.mock('../useChatList', () => ({
  useChatList: () => ({
    chats: listed, initialLoading: false, loadingMore: false, hasMore: false, error: null,
    sentinelRef: { current: null }, scrollRef: { current: null }, addItem: vi.fn(), refresh: vi.fn(),
  }),
}));

afterEach(cleanup);

describe('Recents with identical titles', () => {
  it('finds titles shown twice and ignores untitled chats', () => {
    expect(duplicateTitles([{ title: 'A' }, { title: 'B' }, { title: 'A' }, { title: 'Untitled Chat' }, { title: 'Untitled Chat' }])).toEqual(new Set(['A']));
  });

  it('falls back to the id when there is no usable time', () => {
    expect(disambiguator({ id: 'abcdef123', timestamp: undefined })).toBe('#abcdef');
  });

  it('tells two same-titled rows apart and leaves a unique title alone', () => {
    listed = [
      item('c1', 'QA decide tool trace', '2026-12-04 10:00:00'),
      item('c2', 'QA decide tool trace', '2026-12-04 11:30:00'),
      item('c3', 'Other', '2026-12-04 09:00:00'),
    ];
    render(
      <MemoryRouter>
        <ChatRailHistory selectedChatId={null} onRename={vi.fn()} onFork={vi.fn()} titleRefs={{ current: new Map() }} />
      </MemoryRouter>,
    );
    const a = screen.getByTestId('chat-row-hint-c1').textContent;
    const b = screen.getByTestId('chat-row-hint-c2').textContent;
    expect(a).toBeTruthy();
    expect(a).not.toBe(b);
    expect(screen.queryByTestId('chat-row-hint-c3')).toBeNull();
  });
});
