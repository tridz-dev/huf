import { useEffect, useState } from 'react';

/** The app marks dark mode with data-theme="midnight" on <html>. */
export function isAppDark(root: Element | null | undefined): boolean {
  return root?.getAttribute('data-theme') === 'midnight';
}

/** Live app dark-mode flag; follows runtime theme switches. */
export function useAppIsDark(): boolean {
  const [dark, setDark] = useState(() =>
    typeof document === 'undefined' ? false : isAppDark(document.documentElement),
  );
  useEffect(() => {
    const root = document.documentElement;
    const update = () => setDark(isAppDark(root));
    update();
    const obs = new MutationObserver(update);
    obs.observe(root, { attributes: true, attributeFilter: ['data-theme'] });
    return () => obs.disconnect();
  }, []);
  return dark;
}

/**
 * Rendered documents ship light and dark palettes keyed on
 * <html data-theme="light|dark">. Push the app theme into the iframe so the
 * page follows it instead of the OS preference.
 */
export function applyDocumentTheme(frame: HTMLIFrameElement | null, dark: boolean): void {
  try {
    frame?.contentDocument?.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light');
  } catch {
    // Cross-origin or detached frame: leave the document's own default.
  }
}
