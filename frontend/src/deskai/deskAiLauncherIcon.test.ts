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
  it('mark() returns an inline SVG mark with unique gradient ids', () => {
    const a = api().mark();
    const b = api().mark();
    expect(a.classList.contains('huf-deskai-mark')).toBe(true);
    expect(a.getAttribute('aria-hidden')).toBe('true');
    expect(a.querySelector('svg path.huf-deskai-icon-bubble')).toBeTruthy();
    expect(a.querySelector('linearGradient')?.id).not.toBe(b.querySelector('linearGradient')?.id);
    expect(a.textContent).toBe('');
  });
  it('mark() carries both sparks for the animated glyph', () => {
    const m = api().mark();
    expect(m.querySelector('.huf-deskai-icon-spark')).toBeTruthy();
    expect(m.querySelector('.huf-deskai-icon-spark-sm')).toBeTruthy();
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
    const text = Object.values(css)[0];
    expect(text).toContain('prefers-reduced-motion: reduce');
    expect(text).toContain('[data-theme="dark"]');
    expect(text).toContain('.huf-deskai-badge');
    expect(text).toContain('env(safe-area-inset-bottom');
    expect(text).toContain('.huf-deskai-busy');
    expect(text).toContain(':focus-visible');
  });
});
