import { useEffect, useState, type RefObject } from 'react';

export const MAIN_ID = 'main-content';

/** First focusable element of the shell: visible only while focused. */
export function SkipLink() {
  return (
    <a
      href={`#${MAIN_ID}`}
      onClick={(e) => {
        const main = document.getElementById(MAIN_ID);
        if (!main) return;
        e.preventDefault();
        main.focus();
      }}
      className="sr-only focus-visible:not-sr-only focus-visible:fixed focus-visible:left-3 focus-visible:top-3 focus-visible:z-[100] focus-visible:rounded-md focus-visible:border focus-visible:border-line focus-visible:bg-panel focus-visible:px-3 focus-visible:py-2 focus-visible:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      Skip to main content
    </a>
  );
}

/**
 * Renders a visually hidden h1 only when the page content has none, so every
 * page exposes exactly one level-1 heading.
 */
export function FallbackH1({ mainRef, title }: { mainRef: RefObject<HTMLElement>; title: string }) {
  const [needed, setNeeded] = useState(false);
  useEffect(() => {
    const main = mainRef.current;
    if (!main) return;
    const check = () => {
      const own = main.querySelectorAll('h1:not([data-fallback-h1])').length;
      setNeeded(own === 0);
    };
    check();
    const mo = new MutationObserver(check);
    mo.observe(main, { childList: true, subtree: true });
    return () => mo.disconnect();
  }, [mainRef]);
  return needed ? (
    <h1 data-fallback-h1 className="sr-only">
      {title}
    </h1>
  ) : null;
}
