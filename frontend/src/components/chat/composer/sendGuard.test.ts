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
