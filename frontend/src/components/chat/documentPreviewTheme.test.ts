// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { applyDocumentTheme, isAppDark } from './documentPreviewTheme';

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
