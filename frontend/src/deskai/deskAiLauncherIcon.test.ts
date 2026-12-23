// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const js = import.meta.glob('../../../huf/public/js/deskai/launcher_icon.js', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const css = { a: readFileSync(resolve(process.cwd(), '../huf/public/css/deskai_launcher.css'), 'utf8') };
const api = () => (window as any).hufDeskaiLauncher;

beforeAll(() => { (0, eval)(Object.values(js)[0]); });
beforeEach(() => { document.body.innerHTML = ''; });

describe('hufDeskaiLauncher', () => {
  it('mark() returns a flat inline SVG: solid bubble, one spark, no gradient', () => {
    const a = api().mark();
    expect(a.classList.contains('huf-deskai-mark')).toBe(true);
    expect(a.getAttribute('aria-hidden')).toBe('true');
    expect(a.querySelector('svg path.huf-deskai-icon-bubble')).toBeTruthy();
    expect(a.querySelectorAll('.huf-deskai-icon-spark').length).toBe(1);
    expect(a.querySelector('.huf-deskai-icon-spark-sm')).toBeNull();
    expect(a.querySelector('linearGradient, defs')).toBeNull();
    expect(a.textContent).toBe('');
  });
  it('badge() creates, caps and hides', () => {
    const btn = document.createElement('button');
    api().badge(btn, 3);
    const b = btn.querySelector('.huf-deskai-badge') as HTMLElement;
    expect(b.textContent).toBe('3');
    expect(b.hidden).toBe(false);
    api().badge(btn, 12);
    expect(b.textContent).toBe('9+');
    api().badge(btn, 0);
    expect(b.hidden).toBe(true);
    expect(btn.querySelectorAll('.huf-deskai-badge').length).toBe(1);
  });
  it('badge() carries the count in the launcher aria-label and restores it', () => {
    const btn = document.createElement('button');
    btn.setAttribute('aria-label', 'Open Huf assistant');
    api().badge(btn, 3);
    expect(btn.getAttribute('aria-label')).toBe('Open Huf assistant, 3 new');
    api().badge(btn, 12);
    expect(btn.getAttribute('aria-label')).toBe('Open Huf assistant, 12 new');
    api().badge(btn, 0);
    expect(btn.getAttribute('aria-label')).toBe('Open Huf assistant');
  });
  it('pops only on first appearance', () => {
    const btn = document.createElement('button');
    const b = api().badge(btn, 1) as HTMLElement;
    expect(b.classList.contains('huf-deskai-badge--pop')).toBe(true);
    api().badge(btn, 2);
    expect(b.classList.contains('huf-deskai-badge--pop')).toBe(false);
  });
  it('running swaps the aria-label and tooltip, then restores them (badge count survives)', () => {
    const btn = document.createElement('button');
    btn.setAttribute('aria-label', 'Open Huf assistant');
    btn.dataset.tip = 'Ask Huf';
    api().badge(btn, 2);
    api().setBusy(btn, true);
    expect(btn.getAttribute('aria-label')).toBe('Huf is working\u2026');
    expect(btn.dataset.tip).toBe('Huf is working\u2026');
    expect(btn.getAttribute('aria-busy')).toBe('true');
    api().setBusy(btn, false);
    expect(btn.getAttribute('aria-label')).toBe('Open Huf assistant, 2 new');
    expect(btn.dataset.tip).toBe('Ask Huf');
  });
  it('setBusy() toggles class and aria-busy', () => {
    const el = document.createElement('button');
    api().setBusy(el, true);
    expect(el.classList.contains('huf-deskai-busy')).toBe(true);
    expect(el.getAttribute('aria-busy')).toBe('true');
    api().setBusy(el, false);
    expect(el.classList.contains('huf-deskai-busy')).toBe(false);
    expect(el.hasAttribute('aria-busy')).toBe(false);
  });
  it('css respects reduced motion and dark theme', () => {
    expect(css.a).toContain('prefers-reduced-motion: reduce');
    expect(css.a).toContain('[data-theme="dark"]');
    expect(css.a).toContain('prefers-color-scheme: dark');
    expect(css.a).toContain(':not([data-theme="light"])');
    expect(css.a).toContain('.huf-deskai-badge');
    expect(css.a).toContain('env(safe-area-inset-bottom');
    expect(css.a).toContain('.huf-deskai-busy');
    expect(css.a).toContain('outline: 2px solid var(--dl-ring)');
  });
  it('drops the halo, twinkle, rotate/scale hover and gradients', () => {
    expect(css.a).not.toMatch(/hufdl-(halo|twinkle)/);
    expect(css.a).not.toContain('gradient(120%');
    expect(css.a).not.toMatch(/scale\(1\.0|rotate\(-/);
    expect(css.a).not.toContain('icon-spark-sm');
  });
  const tokens = (block: string) => Object.fromEntries([...block.matchAll(/--(dl-[a-z-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
  const light = tokens(css.a.slice(css.a.indexOf('#huf-deskai-root {'), css.a.indexOf(':root[data-theme="dark"]')));
  const dark = tokens(css.a.slice(css.a.indexOf(':root[data-theme="dark"]'), css.a.indexOf('@media (prefers-color-scheme: dark)')));
  const darkMedia = tokens(css.a.slice(css.a.indexOf('@media (prefers-color-scheme: dark)'), css.a.indexOf('/* the button */')));
  const lum = (hex: string) => {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  };
  const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  it('light tokens', () => {
    expect(light['dl-disc']).toBe('#1f2933');
    expect(light['dl-glyph']).toBe('#fff');
    expect(light['dl-badge-ring']).toBe('#fff');
  });
  it('dark tokens invert the disc and stay legible', () => {
    expect(dark['dl-disc']).toBe('#e9edf1');
    expect(dark['dl-glyph']).toBe('#171717');
    expect(dark['dl-spark']).toBe('#f08a5d');
    expect(dark['dl-ring']).toBe('#f08a5d');
    expect(dark['dl-badge-ring']).toBe('#171717');
    expect(darkMedia['dl-disc']).toBe(dark['dl-disc']);
    expect(darkMedia['dl-spark']).toBe(dark['dl-spark']);
    expect(ratio(dark['dl-disc'], '#171717')).toBeGreaterThanOrEqual(3);
    expect(ratio(dark['dl-glyph'], dark['dl-disc'])).toBeGreaterThanOrEqual(3);
    expect(ratio(dark['dl-spark'], dark['dl-glyph'])).toBeGreaterThanOrEqual(3);
  });
  it('light glyph and fallback spark are legible', () => {
    expect(ratio('#ffffff', light['dl-disc'])).toBeGreaterThanOrEqual(3);
    expect(ratio('#c6511f', '#ffffff')).toBeGreaterThanOrEqual(3);
    expect(ratio('#ffffff', '#1f2933')).toBeGreaterThanOrEqual(3);
  });
});
