import { useCallback, useEffect, useRef, useState } from 'react';

import type { MessageType } from './types';

/** Distance from the bottom (px) within which the viewer still counts as "at the bottom". */
export const STICK_THRESHOLD_PX = 80;

export function isNearBottom(
  el: { scrollHeight: number; scrollTop: number; clientHeight: number },
  threshold = STICK_THRESHOLD_PX
): boolean {
  return el.scrollHeight - el.scrollTop - el.clientHeight <= threshold;
}

export function useChatScrollToBottom(args: {
  chatId: string | null;
  initialLoading: boolean;
  messages: MessageType[];
}) {
  const { chatId, initialLoading, messages } = args;

  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const lastMessageKeyRef = useRef<string | null>(null);
  const didInitialScrollKeyRef = useRef<string | null>(null);
  // Whether the viewer is at the bottom: the transcript follows streaming growth only then.
  const atBottomRef = useRef(true);
  // A smooth programmatic scroll passes through "not at the bottom": don't read it as the viewer leaving.
  const ignoreScrollUntilRef = useRef(0);
  const [showJumpToBottom, setShowJumpToBottom] = useState(false);

  useEffect(() => {
    const el = scrollContainerRef.current;
    if (!el) return;
    const onScroll = () => {
      const near = isNearBottom(el);
      if (!near && Date.now() < ignoreScrollUntilRef.current) return;
      atBottomRef.current = near;
      setShowJumpToBottom(!near);
    };
    el.addEventListener('scroll', onScroll, { passive: true });
    // Content grows while a reply streams (or an image loads): keep following if at the bottom.
    let observer: ResizeObserver | undefined;
    const content = el.firstElementChild;
    if (content && typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(() => {
        if (atBottomRef.current) el.scrollTop = el.scrollHeight;
        else setShowJumpToBottom(!isNearBottom(el));
      });
      observer.observe(content);
    }
    return () => {
      el.removeEventListener('scroll', onScroll);
      observer?.disconnect();
    };
  }, []);

  const scrollToBottom = useCallback((instant = false) => {
    const el = scrollContainerRef.current;
    if (!el) return;

    atBottomRef.current = true;
    ignoreScrollUntilRef.current = Date.now() + (instant ? 150 : 700);
    el.scrollTo({
      top: el.scrollHeight,
      behavior: instant ? 'auto' : 'smooth',
    });
  }, []);

  const jumpToBottom = useCallback(() => {
    atBottomRef.current = true;
    setShowJumpToBottom(false);
    scrollToBottom(false);
  }, [scrollToBottom]);

  const scrollToBottomAfterPaint = useCallback(
    (instant = false) => {
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          scrollToBottom(instant);
        });
      });
    },
    [scrollToBottom]
  );

  // Initial load / chat switch: jump to bottom and set the last key baseline
  useEffect(() => {
    if (initialLoading || messages.length === 0) return;

    const scrollKey = chatId ?? '__new_chat__';
    if (didInitialScrollKeyRef.current === scrollKey) return;

    atBottomRef.current = true;
    scrollToBottomAfterPaint(true);
    lastMessageKeyRef.current = messages[messages.length - 1]?.key ?? null;
    didInitialScrollKeyRef.current = scrollKey;
  }, [initialLoading, chatId, messages.length, scrollToBottomAfterPaint]);

  // New message appended: smooth scroll
  useEffect(() => {
    if (initialLoading || messages.length === 0) return;

    const currentLastKey = messages[messages.length - 1]?.key ?? null;
    if (currentLastKey !== lastMessageKeyRef.current) {
      // The viewer's own message always brings the transcript down; other new rows only
      // follow when the viewer is already at the bottom.
      if (messages[messages.length - 1]?.from === 'user' || atBottomRef.current) {
        scrollToBottomAfterPaint(false);
      }
    }

    lastMessageKeyRef.current = currentLastKey;
  }, [messages, initialLoading, scrollToBottomAfterPaint]);

  return { scrollContainerRef, scrollToBottomAfterPaint, showJumpToBottom, jumpToBottom };
}

