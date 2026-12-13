// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { applyDocumentTheme, isAppDark, themeDocumentHtml, DARK_DOC_BG, DARK_DOC_FG } from './documentPreviewTheme';

const el = (attr: string | null) =>
  ({ getAttribute: () => attr }) as unknown as Element;

describe('document preview theme', () => {
  it('detects the midnight theme as dark', () => {
    expect(isAppDark(el('midnight'))).toBe(true);
    expect(isAppDark(el(null))).toBe(false);
    expect(isAppDark(null)).toBe(false);
  });
  it('sets data-theme inside the frame and tolerates failures', () => {
    const attrs: Record<string, string> = {};
    const frame = {
      contentDocument: { documentElement: { setAttribute: (k: string, v: string) => (attrs[k] = v) } },
    } as unknown as HTMLIFrameElement;
    applyDocumentTheme(frame, true);
    expect(attrs['data-theme']).toBe('dark');
    applyDocumentTheme(frame, false);
    expect(attrs['data-theme']).toBe('light');
    expect(() => applyDocumentTheme(null, true)).not.toThrow();
  });
});

function lum(hex: string): number {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}

describe('themeDocumentHtml', () => {
  const doc = '<!doctype html><html lang="en"><head><title>x</title></head><body style="background:#fff"><p>hi</p></body></html>';
  it('leaves light documents untouched', () => {
    expect(themeDocumentHtml(doc, false)).toBe(doc);
  });
  it('injects a dark background and foreground with readable contrast', () => {
    const out = themeDocumentHtml(doc, true);
    expect(out).toContain(`background:${DARK_DOC_BG} !important`);
    expect(out).toContain(`color:${DARK_DOC_FG} !important`);
    expect(out).toContain('data-theme="dark"');
    expect(out.indexOf('<style data-huf-theme>')).toBeLessThan(out.indexOf('</head>'));
    const [a, b] = [lum(DARK_DOC_BG), lum(DARK_DOC_FG)].sort((x, y) => y - x);
    expect((a + 0.05) / (b + 0.05)).toBeGreaterThan(7);
  });
  it('handles fragments without head', () => {
    expect(themeDocumentHtml('<p>x</p>', true)).toMatch(/^<style data-huf-theme>/);
  });
});
