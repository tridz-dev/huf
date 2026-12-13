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

/** Page colours forced into a dark document preview (WCAG AA+ contrast). */
export const DARK_DOC_BG = '#16161a';
export const DARK_DOC_FG = '#ececee';

/**
 * Documents only switch their text palette on data-theme; their page
 * background stays white, giving light text on a white slab. For dark mode,
 * inject an explicit background/foreground into the srcdoc itself so it holds
 * from first paint, independent of the document's own CSS.
 */
export function themeDocumentHtml(html: string, dark: boolean): string {
  if (!dark) return html;
  const style =
    `<style data-huf-theme>html,body{background:${DARK_DOC_BG} !important;color:${DARK_DOC_FG} !important;}` +
    `html{color-scheme:dark;}</style>`;
  const html5 = html.replace(/<html([^>]*)>/i, (m, attrs: string) =>
    /data-theme=/.test(attrs) ? m : `<html${attrs} data-theme="dark">`,
  );
  if (/<\/head>/i.test(html5)) return html5.replace(/<\/head>/i, `${style}</head>`);
  if (/<body[^>]*>/i.test(html5)) return html5.replace(/<body[^>]*>/i, (m) => `${style}${m}`);
  return style + html5;
}
