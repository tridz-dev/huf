import { useEffect, useRef } from 'react';

/**
 * Call `tick` every `intervalMs` while the page is visible. Polling stops when the tab is hidden
 * or the component unmounts, and one catch-up call runs when the tab becomes visible again.
 */
export function useVisiblePolling(tick: () => unknown, intervalMs = 10_000, enabled = true) {
  const tickRef = useRef(tick);
  tickRef.current = tick;

  useEffect(() => {
    if (!enabled) return;
    let timer: ReturnType<typeof setInterval> | undefined;
    const run = () => {
      try {
        void Promise.resolve(tickRef.current()).catch(() => undefined);
      } catch {
        /* a failed poll is retried on the next tick */
      }
    };
    const start = () => {
      if (timer === undefined) timer = setInterval(run, intervalMs);
    };
    const stop = () => {
      if (timer !== undefined) clearInterval(timer);
      timer = undefined;
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') {
        run();
        start();
      } else {
        stop();
      }
    };
    if (document.visibilityState === 'visible') start();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      stop();
    };
  }, [intervalMs, enabled]);
}
