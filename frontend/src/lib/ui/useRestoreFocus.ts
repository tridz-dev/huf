import { useEffect, useLayoutEffect, useRef } from 'react';

/**
 * Controlled dialogs/sheets/drawers have no Radix Trigger, so on Esc/close focus fell to <body> (WCAG 2.4.3).
 * Remember the focused element when `open` turns true (layout effect: before Radix moves focus into the content)
 * and put focus back after close, unless the element is gone or something else already took focus.
 */
export function useRestoreFocus(open: boolean | undefined) {
  const prev = useRef<HTMLElement | null>(null);
  const wasOpen = useRef(false);
  useLayoutEffect(() => {
    if (open === undefined) return;
    if (open && !wasOpen.current) {
      const a = document.activeElement;
      prev.current = a instanceof HTMLElement && a !== document.body ? a : null;
    }
    wasOpen.current = !!open;
  }, [open]);
  useEffect(() => {
    if (open !== false || !prev.current) return;
    const el = prev.current;
    prev.current = null;
    const t = setTimeout(() => {
      const active = document.activeElement;
      if (el.isConnected && (!active || active === document.body)) el.focus();
    }, 0);
    return () => clearTimeout(t);
  }, [open]);
}
