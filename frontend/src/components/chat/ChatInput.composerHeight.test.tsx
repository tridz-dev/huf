// @vitest-environment jsdom
//
// Composer height: phone width snaps the cap to five whole lines and shows a scroll cue when the
// draft is longer; desktop keeps the 200px cap and shows no cue.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { composerMaxHeight } from './composer/composerHeight';

vi.mock('@/services/streamChatApi', () => ({ sendMessage: vi.fn(), streamingAvailable: true, setStreamingAvailable: vi.fn() }));
vi.mock('@/services/chatApi', () => ({ transcribeAudio: vi.fn(), prepareMessageWithFile: vi.fn(), uploadFileAttachment: vi.fn(), getConversationToolsEnabled: vi.fn().mockResolvedValue(true) }));
vi.mock('@/lib/clientToolDispatcher', () => ({ executeClientToolCallsFromResponse: vi.fn() }));
vi.mock('@/components/ai-elements/speech-input', () => ({ SpeechInput: () => null }));
vi.mock('@/hooks/useVoiceCall', () => ({ useVoiceCall: () => ({ status: 'idle', error: null, start: vi.fn(), end: vi.fn() }) }));
vi.mock('./VoiceCallOverlay', () => ({ VoiceCallOverlay: () => null }));
vi.mock('./useChatAgentIdentity', () => ({ cacheAgentNameForChat: vi.fn() }));
vi.mock('./chatMessageList.mappers', () => ({ cacheReasoning: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('@/hooks/useDesktopHosts', () => ({ refreshDesktopHosts: vi.fn().mockResolvedValue(undefined), useDesktopHosts: () => ({ hosts: [], byDevice: new Map(), loaded: true, error: false, refresh: vi.fn() }) }));

import { ChatInput } from './ChatInput';

function mockViewport(phone: boolean) {
  window.matchMedia = ((q: string) => ({ matches: phone && q.includes('max-width: 639px'), media: q, addEventListener: vi.fn(), removeEventListener: vi.fn(), addListener: vi.fn(), removeListener: vi.fn(), onchange: null, dispatchEvent: vi.fn() })) as unknown as typeof window.matchMedia;
}

function mountWithDraft(scrollHeight: number) {
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(scrollHeight);
  vi.spyOn(window, 'getComputedStyle').mockReturnValue({ fontSize: '13px', lineHeight: '20px', paddingTop: '11px', paddingBottom: '4px' } as CSSStyleDeclaration);
  render(
    <MemoryRouter>
      <ChatInput chatId="c1" agentName="Agent" isCreatingConversationRef={{ current: false }} newlyCreatedConversationIdRef={{ current: null }} setMessages={vi.fn()} onStatusChange={vi.fn()} />
    </MemoryRouter>,
  );
  return screen.getByPlaceholderText(/Write a message/) as HTMLTextAreaElement;
}

async function typeDraft(box: HTMLTextAreaElement) {
  const { fireEvent } = await import('@testing-library/react');
  await act(async () => { fireEvent.change(box, { target: { value: 'a long draft '.repeat(40) } }); });
}

beforeEach(() => {
  vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => { cb(0); return 0; });
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('composerMaxHeight', () => {
  it('keeps the desktop cap and snaps phone to five lines plus padding', () => {
    expect(composerMaxHeight(false, 20, 15)).toBe(200);
    expect(composerMaxHeight(true, 20, 15)).toBe(115);
    expect(composerMaxHeight(true, 0, 15)).toBe(115);
  });
});

describe('ChatInput composer height', () => {
  it('on a phone caps at five whole lines and shows the scroll cue for a long draft', async () => {
    mockViewport(true);
    const box = mountWithDraft(400);
    await typeDraft(box);
    await waitFor(() => expect(screen.getByTestId('composer-scroll-cue')).toBeInTheDocument());
    expect(box.style.maxHeight).toBe('115px');
    expect(box.style.height).toBe('115px');
    expect(box.style.overflowY).toBe('auto');
    expect(box).toHaveAttribute('aria-describedby', 'chat-composer-scroll-cue');
  });

  it('on a phone shows no cue when the draft fits', async () => {
    mockViewport(true);
    const box = mountWithDraft(80);
    await typeDraft(box);
    await waitFor(() => expect(box.style.height).toBe('80px'));
    expect(screen.queryByTestId('composer-scroll-cue')).toBeNull();
  });

  it('on desktop keeps the 200px cap and never shows the cue', async () => {
    mockViewport(false);
    const box = mountWithDraft(400);
    await typeDraft(box);
    await waitFor(() => expect(box.style.height).toBe('200px'));
    expect(box.style.overflowY).toBe('auto');
    expect(screen.queryByTestId('composer-scroll-cue')).toBeNull();
  });
});
