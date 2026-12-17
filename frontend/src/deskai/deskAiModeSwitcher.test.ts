// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const sources = import.meta.glob('../../../huf/public/js/deskai/layout_modes.js', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;
const script = Object.values(sources)[0];

type Layout = {
  init: (r: HTMLElement, p: HTMLElement, o: { headerEl?: HTMLElement }) => void;
  set: (m: string) => void;
  get: () => string;
  handleEscape: () => boolean;
  switcherEl: () => HTMLElement;
  menuEl: () => HTMLElement;
  isNarrow: () => boolean;
  destroy: () => void;
};
const L = () => (window as unknown as { hufDeskaiLayout: Layout }).hufDeskaiLayout;

let root: HTMLElement, panel: HTMLElement, header: HTMLElement, composer: HTMLTextAreaElement;
let roCallback: ((e: unknown[]) => void) | null = null;
const historyClick = vi.fn();

class FakeRO {
  constructor(cb: (e: unknown[]) => void) { roCallback = cb; }
  observe() {}
  disconnect() {}
}
const resizeTo = (w: number) => roCallback?.([{ contentRect: { width: w } }]);
const trigger = () => header.querySelector('.huf-deskai-lm-trigger') as HTMLButtonElement;
const more = () => header.querySelector('.huf-deskai-lm-more') as HTMLButtonElement;
const menu = () => L().menuEl();
const items = () => [...menu().querySelectorAll<HTMLElement>('[role^="menuitem"]')];
const key = (el: Element, k: string) => el.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true }));

beforeEach(() => {
  localStorage.clear();
  roCallback = null;
  historyClick.mockClear();
  Object.defineProperty(window, 'innerWidth', { value: 1280, configurable: true });
  (window as unknown as { ResizeObserver: unknown }).ResizeObserver = FakeRO;
  new Function(script)();
  document.body.replaceChildren();
  root = document.createElement('div');
  panel = document.createElement('section');
  header = document.createElement('header');
  const hist = document.createElement('button');
  hist.className = 'huf-dh-open';
  hist.addEventListener('click', historyClick);
  const close = document.createElement('button');
  close.className = 'huf-deskai-close';
  header.append(hist, close);
  composer = document.createElement('textarea');
  panel.append(header, composer);
  root.append(panel);
  document.body.append(root);
  panel.hidden = false;
  L().init(root, panel, { headerEl: header });
});
afterEach(() => { L().destroy(); document.body.replaceChildren(); });

describe('DeskAI layout mode menu', () => {
  it('opens from the single mode button with menu semantics and the current mode checked', () => {
    expect(trigger().getAttribute('aria-haspopup')).toBe('menu');
    expect(trigger().getAttribute('aria-expanded')).toBe('false');
    expect(menu().hidden).toBe(true);
    trigger().click();
    expect(menu().hidden).toBe(false);
    expect(menu().getAttribute('role')).toBe('menu');
    expect(trigger().getAttribute('aria-expanded')).toBe('true');
    const rows = items();
    expect(rows.map((r) => r.textContent?.trim())).toEqual(['Floating', 'Dock right', 'Full screen']);
    expect(rows.every((r) => r.getAttribute('role') === 'menuitemradio')).toBe(true);
    expect(rows.map((r) => r.getAttribute('aria-checked'))).toEqual(['true', 'false', 'false']);
    expect(menu().textContent).toContain('Shift+Alt+M');
  });

  it('selecting a row changes and persists the mode, then closes the menu', () => {
    trigger().click();
    items()[1].click();
    expect(L().get()).toBe('dock');
    expect(localStorage.getItem('huf_deskai_layout')).toBe('dock');
    expect(menu().hidden).toBe(true);
    expect(trigger().getAttribute('aria-expanded')).toBe('false');
  });

  it('supports arrow keys, Enter and Escape, and closes on an outside click', () => {
    trigger().click();
    expect(document.activeElement).toBe(items()[0]);
    key(items()[0], 'ArrowDown');
    expect(document.activeElement).toBe(items()[1]);
    key(items()[1], 'ArrowUp');
    key(items()[0], 'ArrowUp');
    expect(document.activeElement).toBe(items()[2]);
    key(items()[2], 'Escape');
    expect(menu().hidden).toBe(true);
    expect(document.activeElement).toBe(trigger());
    trigger().click();
    document.body.click();
    expect(menu().hidden).toBe(true);
    trigger().click();
    items()[1].focus();
    items()[1].click(); // Enter on a focused button dispatches a click
    expect(L().get()).toBe('dock');
  });

  it('Shift+Alt+M cycles float, dock, full screen', () => {
    const fire = () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'M', code: 'KeyM', shiftKey: true, altKey: true, bubbles: true }));
    fire(); expect(L().get()).toBe('dock');
    fire(); expect(L().get()).toBe('focus');
    fire(); expect(L().get()).toBe('float');
  });
});

describe('DeskAI full screen', () => {
  it('shows a labelled segmented control and an exit button', () => {
    L().set('focus');
    expect(panel.classList.contains('huf-deskai-lm-full')).toBe(true);
    const seg = [...header.querySelectorAll('.huf-deskai-lm-seg-btn')];
    expect(seg.map((b) => b.textContent)).toEqual(['Floating', 'Dock right', 'Full screen']);
    expect(seg[2].getAttribute('aria-checked')).toBe('true');
    expect(header.querySelector('.huf-deskai-lm-exit')?.textContent).toContain('Exit full screen');
  });

  it('Escape returns to the previous mode, not always floating', () => {
    L().set('dock');
    L().set('focus');
    expect(L().handleEscape()).toBe(true);
    expect(L().get()).toBe('dock');
    expect(L().handleEscape()).toBe(false);
    L().set('focus');
    (header.querySelector('.huf-deskai-lm-exit') as HTMLElement).click();
    expect(L().get()).toBe('dock');
  });

  it('Escape keeps full screen while the composer has text, and first closes an open menu', () => {
    L().set('dock');
    L().set('focus');
    composer.value = 'draft';
    expect(L().handleEscape()).toBe(true);
    expect(L().get()).toBe('focus');
    composer.value = '';
    (header.querySelector('.huf-deskai-lm-seg-btn[data-mode="float"]') as HTMLElement).click();
    L().set('focus');
    expect(L().get()).toBe('focus');
    trigger().click();
    expect(menu().hidden).toBe(false);
    expect(L().handleEscape()).toBe(true);
    expect(menu().hidden).toBe(true);
    expect(L().get()).toBe('focus');
    expect(L().handleEscape()).toBe(true);
    expect(L().get()).toBe('float');
  });
});

describe('DeskAI narrow header', () => {
  it('collapses to a more menu holding History and the layouts under 360px', () => {
    expect(L().isNarrow()).toBe(false);
    resizeTo(340);
    expect(L().isNarrow()).toBe(true);
    expect(panel.classList.contains('huf-deskai-narrow')).toBe(true);
    more().click();
    expect(more().getAttribute('aria-expanded')).toBe('true');
    const rows = items();
    expect(rows.map((r) => r.textContent?.trim())).toEqual(['History', 'Floating', 'Dock right', 'Full screen']);
    rows[0].click();
    expect(historyClick).toHaveBeenCalledTimes(1);
    more().click();
    items()[2].click();
    expect(L().get()).toBe('dock');
    resizeTo(420);
    expect(L().isNarrow()).toBe(false);
    expect(panel.classList.contains('huf-deskai-narrow')).toBe(false);
  });

  it('collapses on a phone-width viewport regardless of the panel width', () => {
    L().destroy();
    Object.defineProperty(window, 'innerWidth', { value: 400, configurable: true });
    L().init(root, panel, { headerEl: header });
    expect(L().isNarrow()).toBe(true);
  });
});
