import { afterEach, describe, expect, it, vi } from 'vitest';
vi.mock('@/services/chatApi', () => ({ getConversation: vi.fn() }));
import { dispatchConversationTitleUpdated } from './useConversationTitleFallback';

// Rename (B-12): the title editor announces the new title so the header and
// rail rows update without a reload. Node env has no window, so stub one.
describe('dispatchConversationTitleUpdated', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('emits huf:conversation-title-updated with the new title', () => {
    const target = new EventTarget();
    vi.stubGlobal('window', target);
    const seen: unknown[] = [];
    target.addEventListener('huf:conversation-title-updated', (e) =>
      seen.push((e as CustomEvent).detail)
    );
    dispatchConversationTitleUpdated({ conversationId: 'c1', title: 'Renamed', animate: false });
    expect(seen).toEqual([{ conversationId: 'c1', title: 'Renamed', animate: false }]);
  });
});
