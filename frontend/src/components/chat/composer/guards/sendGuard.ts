import type { MutableRefObject } from 'react';

/**
 * Synchronous single-flight lock for the composer. `isSubmitting` is React
 * state and only updates after a render, so two rapid Enter presses (or an
 * Enter plus a click) both see it false. A ref flips immediately.
 */
export interface SendLock {
  tryAcquire(): boolean;
  release(): void;
  readonly held: boolean;
}

export function createSendLock(): SendLock {
  let held = false;
  return {
    tryAcquire() {
      if (held) return false;
      held = true;
      return true;
    },
    release() {
      held = false;
    },
    get held() {
      return held;
    },
  };
}

/** How long the "conversation is being created" marker outlives navigation to the new chat. */
export const CREATING_REF_RELEASE_MS = 500;

/**
 * Clear `isCreatingConversationRef` after a turn that may have created a
 * conversation. When the conversation was created the marker is held briefly
 * so the navigation to it does not reload an empty history over the optimistic
 * messages; otherwise it is released at once. Every exit path of a turn must
 * call this (B-08: the voice-note path never did, leaving the ref stuck).
 */
export function releaseCreatingConversation(
  ref: MutableRefObject<boolean>,
  conversationCreated: boolean,
  schedule: (fn: () => void, ms: number) => unknown = setTimeout,
): void {
  if (conversationCreated) {
    schedule(() => {
      ref.current = false;
    }, CREATING_REF_RELEASE_MS);
  } else {
    ref.current = false;
  }
}

/** After a send, a click on the swapped-in Stop button inside this window is a double-click, not a stop. */
export const STOP_GRACE_MS = 400;

export interface StopGuard {
  markSent(): void;
  blocked(): boolean;
}

export function createStopGuard(now: () => number = Date.now, graceMs = STOP_GRACE_MS): StopGuard {
  let sentAt = -Infinity;
  return {
    markSent() {
      sentAt = now();
    },
    blocked() {
      return now() - sentAt < graceMs;
    },
  };
}
