// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { forwardRef } from 'react';
import type { MessageType } from './types';

const { getConversationMessages, getConversation, toastError, hookSnapshots, observers } = vi.hoisted(() => ({
  getConversationMessages: vi.fn(),
  getConversation: vi.fn(),
  toastError: vi.fn(),
  hookSnapshots: [] as Array<{ ids: string[]; error: string | null; hasMore: boolean; loadingMore: boolean }>,
  observers: [] as Array<{ disconnected: boolean; trigger: () => void }>,
}));

vi.mock('@/services/chatApi', () => ({
  getConversationMessages,
  getConversation,
  createAgentRunFeedback: vi.fn(),
  getConversationFeedback: () => Promise.resolve({}),
  hostFromConversation: () => null,
}));
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('@/hooks/useChatSocket', () => ({ useChatSocket: vi.fn() }));
vi.mock('@/lib/clientToolDispatcher', () => ({ resetClientToolCallTracking: vi.fn() }));
vi.mock('./useChatAgentIdentity', () => ({
  useChatAgentIdentity: () => ({
    agentName: 'agent-a', agentDisplayName: 'Agent A', agentModel: 'test-model', agentDescription: '',
    agentColor: undefined, starterPrompts: [], showToolExecutionDetails: false,
    allowFileUpload: false, maxUploadSizeMb: 1, runImmediately: false, autonamingOfConversationTitle: false,
  }),
}));
vi.mock('./confirmation/useToolConfirmations', () => ({
  useToolConfirmations: () => ({ confirmations: {}, upsertConfirmation: vi.fn(), handleApproval: vi.fn(), handleConfirmationDecided: vi.fn() }),
}));
vi.mock('./confirmation/PendingConfirmationCards', () => ({ PendingConfirmationCards: () => null }));
vi.mock('./realtime/useFrontendToolCall', () => ({ useFrontendToolCall: () => vi.fn() }));
vi.mock('./useRunStatusPolling', () => ({ useRunStatusPolling: vi.fn(() => ({ stalledRuns: new Set<string>(), checkStatus: vi.fn() })) }));
vi.mock('./usePendingRunHydration', () => ({ usePendingRunHydration: vi.fn() }));
vi.mock('./useConversationTitleFallback', () => ({
  useConversationTitlePostSuccessFallback: vi.fn(), dispatchConversationTitleUpdated: vi.fn(),
}));
vi.mock('./useChatScrollToBottom', () => ({
  useChatScrollToBottom: () => ({ scrollContainerRef: { current: null }, scrollToBottomAfterPaint: vi.fn() }),
}));
vi.mock('./composer/cancelledRuns', () => ({
  useCancelledRuns: (_chatId: string | null, _items: unknown[], messages: MessageType[]) => messages,
  findPendingRunId: () => null,
}));
vi.mock('./ChatInput', () => ({ ChatInput: forwardRef(() => null) }));
vi.mock('./EmptyChatState', () => ({ ColdStartHero: () => null, StarterPromptGrid: () => null }));
vi.mock('./OutputsCard', () => ({ OutputsCard: () => null }));
vi.mock('./ChatMessage', () => ({
  ChatMessage: ({ message }: { message: MessageType }) => <p data-testid={`message-${message.key}`}>{message.versions[0]?.content}</p>,
}));
vi.mock('@/hooks/useInfiniteScroll', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/hooks/useInfiniteScroll')>();
  return {
    ...actual,
    useInfiniteScroll: (options: unknown) => {
      const result = actual.useInfiniteScroll(options as never);
      hookSnapshots.push({
        ids: result.items.map((item) => (item as { id?: string }).id ?? ''),
        error: result.error?.message ?? null,
        hasMore: result.hasMore,
        loadingMore: result.loadingMore,
      });
      return result;
    },
  };
});

import { ChatMessageList } from './ChatMessageList';

class ControlledIntersectionObserver {
  disconnected = false;
  private readonly callback: IntersectionObserverCallback;
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback;
    observers.push(this);
  }
  observe() {}
  unobserve() {}
  disconnect() { this.disconnected = true; }
  trigger() {
    if (!this.disconnected) {
      this.callback([{ isIntersecting: true, target: document.createElement('div') } as unknown as IntersectionObserverEntry], this as unknown as IntersectionObserver);
    }
  }
}

const recentMessage = {
  id: 'message-recent', conversation: 'chat-1', content: 'Recent persisted message', isAgent: false,
};
const olderMessage = {
  id: 'message-older', conversation: 'chat-1', content: 'Older persisted message', isAgent: true,
};

function renderChat() {
  return render(<MemoryRouter><ChatMessageList chatId="chat-1" /></MemoryRouter>);
}

beforeEach(() => {
  vi.resetAllMocks();
  hookSnapshots.length = 0;
  observers.length = 0;
  vi.stubGlobal('IntersectionObserver', ControlledIntersectionObserver);
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => { callback(0); return 1; });
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
  getConversation.mockResolvedValue({ title: 'Test conversation' });
});

afterEach(() => vi.unstubAllGlobals());

describe('ChatMessageList older-page recovery', () => {
  it('keeps the transcript visible and exposes a same-page retry after older-page failure', async () => {
    getConversationMessages
      .mockResolvedValueOnce({ data: [recentMessage], hasMore: true })
      .mockRejectedValueOnce(new Error('older page unavailable'));
    const originalGetComputedStyle = window.getComputedStyle.bind(window);
    vi.spyOn(window, 'getComputedStyle').mockImplementation((element) => {
      const style = originalGetComputedStyle(element);
      if ((element as HTMLElement).classList?.contains('overflow-y-auto')) {
        return new Proxy(style, {
          get(target, key) {
            return key === 'overflowY' ? 'auto' : Reflect.get(target, key, target);
          },
        });
      }
      return style;
    });
    renderChat();

    expect(await screen.findByText('Recent persisted message')).toBeInTheDocument();
    await waitFor(() => expect(observers.some((observer) => !observer.disconnected)).toBe(true));
    const scrollContainer = document.querySelector('.overflow-y-auto') as HTMLDivElement;
    Object.defineProperty(scrollContainer, 'scrollHeight', { configurable: true, value: 1000, writable: true });
    Object.defineProperty(scrollContainer, 'scrollTop', { configurable: true, value: 300, writable: true });
    const activeObserver = observers.find((observer) => !observer.disconnected)!;
    await act(async () => activeObserver.trigger());
    await waitFor(() => expect(getConversationMessages).toHaveBeenCalledTimes(2));
    expect(getConversationMessages).toHaveBeenNthCalledWith(1, { conversation: 'chat-1', limit: 20, start: 0 });
    expect(getConversationMessages).toHaveBeenNthCalledWith(2, { conversation: 'chat-1', limit: 20, start: 20 });

    await waitFor(() => expect(toastError).toHaveBeenCalled());
    expect(toastError).toHaveBeenCalledWith('Failed to load messages', expect.objectContaining({ description: 'older page unavailable' }));
    expect(screen.getByText('Recent persisted message')).toBeInTheDocument();
    expect(screen.queryByText('Failed to load messages')).toBeNull();
    const failedHookState = [...hookSnapshots].reverse().find((snapshot) => snapshot.error === 'older page unavailable');
    expect(failedHookState).toMatchObject({ ids: ['message-recent'], hasMore: true, loadingMore: false });
    expect(observers.every((observer) => observer.disconnected)).toBe(true);
    expect(scrollContainer.scrollTop).toBe(300);

    await new Promise((resolve) => setTimeout(resolve, 300));
    for (const observer of observers) observer.trigger();
    expect(getConversationMessages).toHaveBeenCalledTimes(2);

    const retryButton = screen.getByRole('button', { name: 'Retry' });
    let resolveRetry!: (response: { data: typeof olderMessage[]; hasMore: boolean }) => void;
    getConversationMessages.mockImplementationOnce(() => new Promise((resolve) => { resolveRetry = resolve; }));
    await act(async () => {
      fireEvent.click(retryButton);
      fireEvent.click(retryButton);
    });
    await waitFor(() => expect(getConversationMessages).toHaveBeenCalledTimes(3));
    expect(getConversationMessages).toHaveBeenNthCalledWith(3, { conversation: 'chat-1', limit: 20, start: 20 });
    expect([...hookSnapshots].reverse().find((snapshot) => snapshot.loadingMore)?.loadingMore).toBe(true);
    Object.defineProperty(scrollContainer, 'scrollHeight', { configurable: true, value: 1200 });
    await act(async () => resolveRetry({ data: [olderMessage], hasMore: false }));
    expect(await screen.findByText('Older persisted message')).toBeInTheDocument();
    expect(screen.getAllByText('Recent persisted message')).toHaveLength(1);
    expect(screen.getAllByText('Older persisted message')).toHaveLength(1);
    expect(scrollContainer.scrollTop).toBe(500);
    expect(getConversationMessages).toHaveBeenCalledTimes(3);
  });

  it('appends an older page through the sentinel when the request succeeds', async () => {
    getConversationMessages
      .mockResolvedValueOnce({ data: [recentMessage], hasMore: true })
      .mockResolvedValueOnce({ data: [olderMessage], hasMore: false });
    renderChat();

    expect(await screen.findByText('Recent persisted message')).toBeInTheDocument();
    await waitFor(() => expect(observers.some((observer) => !observer.disconnected)).toBe(true));
    await act(async () => observers.find((observer) => !observer.disconnected)!.trigger());
    expect(await screen.findByText('Older persisted message')).toBeInTheDocument();
    expect(screen.getByText('Recent persisted message')).toBeInTheDocument();
    expect(screen.getAllByText('Recent persisted message')).toHaveLength(1);
    expect(screen.getAllByText('Older persisted message')).toHaveLength(1);
    expect(getConversationMessages).toHaveBeenNthCalledWith(2, { conversation: 'chat-1', limit: 20, start: 20 });
  });

  it('shows the first-page error state with a retry control and no message list', async () => {
    getConversationMessages.mockRejectedValueOnce(new Error('conversation unavailable'));
    renderChat();

    expect(await screen.findByText("Couldn't load this conversation")).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry|try again/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /load more/i })).toBeNull();
    expect(getConversationMessages).toHaveBeenCalledTimes(1);
    expect(getConversationMessages).toHaveBeenCalledWith({ conversation: 'chat-1', limit: 20, start: 0 });
    expect(observers).toHaveLength(0);
    expect(toastError.mock.calls[0][1]).not.toHaveProperty('action');
  });

  it('does not merge a pending older-page response into the next conversation', async () => {
    let resolveStale!: (response: { data: typeof olderMessage[]; hasMore: boolean }) => void;
    getConversationMessages.mockImplementation((params: { conversation: string; start: number }) => {
      if (params.conversation === 'chat-a' && params.start === 0) {
        return Promise.resolve({ data: [{ ...recentMessage, conversation: 'chat-a', content: 'Chat A latest' }], hasMore: true });
      }
      if (params.conversation === 'chat-a') {
        return new Promise((resolve) => { resolveStale = resolve; });
      }
      return Promise.resolve({ data: [{ ...recentMessage, id: 'message-b', conversation: 'chat-b', content: 'Chat B latest' }], hasMore: false });
    });

    const view = render(<MemoryRouter><ChatMessageList chatId="chat-a" /></MemoryRouter>);
    expect(await screen.findByText('Chat A latest')).toBeInTheDocument();
    await waitFor(() => expect(observers.some((observer) => !observer.disconnected)).toBe(true));
    await act(async () => observers.find((observer) => !observer.disconnected)!.trigger());
    await waitFor(() => expect(getConversationMessages).toHaveBeenCalledTimes(2));

    view.rerender(<MemoryRouter><ChatMessageList chatId="chat-b" /></MemoryRouter>);
    expect(await screen.findByText('Chat B latest')).toBeInTheDocument();
    expect(getConversationMessages).toHaveBeenNthCalledWith(3, { conversation: 'chat-b', limit: 20, start: 0 });
    await act(async () => resolveStale({ data: [{ ...olderMessage, conversation: 'chat-a', content: 'Chat A stale older' }], hasMore: false }));
    expect(screen.getByText('Chat B latest')).toBeInTheDocument();
    expect(screen.queryByText('Chat A stale older')).toBeNull();
    const currentState = [...hookSnapshots].reverse().find((snapshot) => snapshot.ids.includes('message-b'));
    expect(currentState?.ids).toEqual(['message-b']);
  });
  it('ignores an older-page rejection after opening a blank chat', async () => {
    let rejectPage!: (error: Error) => void;
    getConversationMessages
      .mockResolvedValueOnce({ data: [recentMessage], hasMore: true })
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectPage = reject; }));
    const view = renderChat();
    await screen.findByText('Recent persisted message');
    await waitFor(() => expect(observers.some((observer) => !observer.disconnected)).toBe(true));
    await act(async () => observers.find((observer) => !observer.disconnected)!.trigger());
    await waitFor(() => expect(getConversationMessages).toHaveBeenCalledTimes(2));

    view.rerender(<MemoryRouter><ChatMessageList chatId={null} /></MemoryRouter>);
    await act(async () => rejectPage(new Error('obsolete page failure')));
    expect(screen.queryByText('Failed to load messages')).toBeNull();
    expect(toastError).not.toHaveBeenCalled();
  });

  it('does not repeat the previous conversation’s error toast on navigation', async () => {
    getConversationMessages
      .mockRejectedValueOnce(new Error('chat one unavailable'))
      .mockResolvedValueOnce({ data: [{ ...recentMessage, conversation: 'chat-2' }], hasMore: false });
    const view = renderChat();
    await screen.findByText("Couldn't load this conversation");
    expect(toastError).toHaveBeenCalledTimes(1);

    view.rerender(<MemoryRouter><ChatMessageList chatId="chat-2" /></MemoryRouter>);
    await screen.findByText('Recent persisted message');
    expect(screen.queryByText("Couldn't load this conversation")).toBeNull();
    expect(toastError).toHaveBeenCalledTimes(1);
  });

});
