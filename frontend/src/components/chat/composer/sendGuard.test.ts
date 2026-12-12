import { describe, expect, it, vi } from 'vitest';
import { createSendLock, releaseCreatingConversation, CREATING_REF_RELEASE_MS } from './sendGuard';

describe('createSendLock (double-send guard)', () => {
  it('lets only the first of two synchronous sends through until released', () => {
    const lock = createSendLock();
    expect(lock.tryAcquire()).toBe(true);
    expect(lock.tryAcquire()).toBe(false);
    lock.release();
    expect(lock.tryAcquire()).toBe(true);
  });
});

describe('releaseCreatingConversation (B-08)', () => {
  it('clears the ref at once when no conversation was created (voice note in an existing chat or failure)', () => {
    const ref = { current: true };
    releaseCreatingConversation(ref, false);
    expect(ref.current).toBe(false);
  });

  it('holds the ref briefly after a conversation was created, then clears it - never leaves it stuck', () => {
    vi.useFakeTimers();
    const ref = { current: true };
    releaseCreatingConversation(ref, true);
    expect(ref.current).toBe(true);
    vi.advanceTimersByTime(CREATING_REF_RELEASE_MS);
    expect(ref.current).toBe(false);
    vi.useRealTimers();
  });
});

import { createStopGuard } from './sendGuard';
import { isImeEnter } from './inputGuards';

describe('stop guard (V3-02)', () => {
  it('ignores Stop for 400ms after a send, then allows it', () => {
    let t = 1000;
    const g = createStopGuard(() => t);
    expect(g.blocked()).toBe(false);
    g.markSent();
    t += 399;
    expect(g.blocked()).toBe(true);
    t += 2;
    expect(g.blocked()).toBe(false);
  });
});

describe('IME guard (V3-01)', () => {
  it('flags Enter during composition and keyCode 229, not plain Enter', () => {
    expect(isImeEnter({ key: 'Enter', nativeEvent: { isComposing: true } })).toBe(true);
    expect(isImeEnter({ key: 'Enter', keyCode: 229, nativeEvent: {} })).toBe(true);
    expect(isImeEnter({ key: 'Enter', keyCode: 13, nativeEvent: { isComposing: false } })).toBe(false);
    expect(isImeEnter({ key: 'a', nativeEvent: { isComposing: true } })).toBe(false);
  });
});
