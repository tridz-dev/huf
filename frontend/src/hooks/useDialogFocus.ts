import { useEffect, type RefObject } from 'react';

const FOCUSABLE =
  'a[href],button:not([disabled]),textarea:not([disabled]),input:not([disabled]):not([type="hidden"]),select:not([disabled]),[tabindex]:not([tabindex="-1"])';

/**
 * Index to focus when Tab / Shift+Tab is pressed inside a trapped container,
 * or null when the browser's default movement stays inside the container.
 * `current` is the index of the focused element in the focusable list, or -1
 * when focus is outside the list (e.g. on the container itself).
 */
export function trapTarget(count: number, current: number, shift: boolean): number | null {
  if (count === 0) return -1;
  if (shift && current <= 0) return count - 1;
  if (!shift && current === count - 1) return 0;
  if (current === -1) return shift ? count - 1 : 0;
  return null;
}

// Recent focus targets, newest last. A child of the region can take focus in its own effect before
// this hook runs, so the element that had focus when the region opened is looked up here.
const recentFocus: HTMLElement[] = [];
if (typeof document !== 'undefined') {
  document.addEventListener(
    'focusin',
    (event) => {
      const target = event.target;
      if (!(target instanceof HTMLElement) || target === document.body) return;
      if (recentFocus[recentFocus.length - 1] === target) return;
      recentFocus.push(target);
      if (recentFocus.length > 8) recentFocus.shift();
    },
    true,
  );
}

/** The last focused element that is outside `container` and still in the document. */
export function focusBefore(container: HTMLElement, history: readonly HTMLElement[] = recentFocus): HTMLElement | null {
  for (let i = history.length - 1; i >= 0; i -= 1) {
    const el = history[i];
    if (el.isConnected && !container.contains(el)) return el;
  }
  return null;
}

/**
 * Focus management for a modal-like region (mobile sheet, rail drawer): on
 * activation moves focus inside, traps Tab, and returns focus to the element
 * that had it before when the region closes. Esc handling stays with the
 * caller so it can respect open menus/dialogs.
 */
export function useDialogFocus(active: boolean, containerRef: RefObject<HTMLElement | null>): void {
  useEffect(() => {
    if (!active) return;
    const container = containerRef.current;
    if (!container) return;
    const focused = document.activeElement as HTMLElement | null;
    const previous = focused && focused !== document.body && !container.contains(focused) ? focused : focusBefore(container);

    const list = () =>
      Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null || el === document.activeElement);

    const first = list()[0];
    if (first) first.focus();
    else {
      container.tabIndex = -1;
      container.focus();
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return;
      const items = list();
      const idx = items.indexOf(document.activeElement as HTMLElement);
      const target = trapTarget(items.length, idx, event.shiftKey);
      if (target === null) return;
      event.preventDefault();
      if (target === -1) container.focus();
      else items[target].focus();
    };
    container.addEventListener('keydown', onKeyDown);
    return () => {
      container.removeEventListener('keydown', onKeyDown);
      const restore = () => {
        const current = document.activeElement;
        if (current && current !== document.body && !container.contains(current)) return;
        if (previous && document.contains(previous)) previous.focus();
        else document.querySelector<HTMLElement>('[data-rail-opener]')?.focus();
      };
      restore();
      // The opener can re-render (or the closing layer still holds focus) in
      // the same commit; settle on the next frame if focus fell to <body>.
      requestAnimationFrame(() => {
        if (!document.activeElement || document.activeElement === document.body) restore();
      });
    };
  }, [active, containerRef]);
}
