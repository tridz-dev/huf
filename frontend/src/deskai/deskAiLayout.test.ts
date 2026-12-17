// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const sources = import.meta.glob('../../../huf/public/js/deskai/layout_modes.js', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;
const script = Object.values(sources)[0];

type Layout = {
  init: (r: HTMLElement, p: HTMLElement, o: { onChange?: (m: string, e: string) => void; headerEl?: HTMLElement }) => void;
  set: (m: string) => void;
  get: () => string;
  toggleCollapse: () => void;
  handleEscape: () => boolean;
  switcherEl: () => HTMLElement;
  destroy: () => void;
};
const L = () => (window as unknown as { hufDeskaiLayout: Layout }).hufDeskaiLayout;

let root: HTMLElement, panel: HTMLElement, header: HTMLElement;
const onChange = vi.fn();

function mount() {
  document.body.replaceChildren();
  root = document.createElement('div');
  root.id = 'huf-deskai-root';
  panel = document.createElement('section');
  panel.className = 'huf-deskai-panel';
  header = document.createElement('header');
  const close = document.createElement('button');
  close.className = 'huf-deskai-close';
  header.append(close);
  panel.append(header);
  root.append(panel);
  document.body.append(root);
  L().init(root, panel, { onChange, headerEl: header });
}

beforeEach(() => {
  localStorage.clear();
  onChange.mockClear();
  Object.defineProperty(window, 'innerWidth', { value: 1280, configurable: true });
  new Function(script)();
  mount();
});
afterEach(() => { L().destroy(); document.body.replaceChildren(); });

describe('DeskAI layout modes', () => {
  it('defaults to float and renders the layout switcher before the close button', () => {
    expect(L().get()).toBe('float');
    expect(L().switcherEl().querySelectorAll('.huf-deskai-lm-seg-btn').length).toBe(3);
    expect(L().switcherEl().querySelector('.huf-deskai-lm-trigger')).not.toBeNull();
    expect(header.firstElementChild).toBe(L().switcherEl());
  });

  it('set/get persists and applies root and body classes', () => {
    panel.hidden = false;
    L().set('dock');
    expect(L().get()).toBe('dock');
    expect(localStorage.getItem('huf_deskai_layout')).toBe('dock');
    expect(root.classList.contains('huf-deskai-mode-dock')).toBe(true);
    expect(document.body.classList.contains('huf-deskai-docked')).toBe(true);
    L().set('focus');
    expect(document.body.classList.contains('huf-deskai-docked')).toBe(false);
    expect(root.classList.contains('huf-deskai-mode-focus')).toBe(true);
    expect(onChange).toHaveBeenLastCalledWith('focus', 'focus');
  });

  it('applies mode classes only while the panel is open', async () => {
    panel.hidden = true;
    L().set('focus');
    expect(root.classList.contains('huf-deskai-mode-focus')).toBe(false);
    expect(document.body.classList.contains('huf-deskai-focus')).toBe(false);
    L().set('dock');
    expect(root.classList.contains('huf-deskai-mode-dock')).toBe(false);
    panel.hidden = false;
    await Promise.resolve();
    expect(root.classList.contains('huf-deskai-mode-dock')).toBe(true);
    panel.hidden = true;
    await Promise.resolve();
    expect(root.classList.contains('huf-deskai-mode-dock')).toBe(false);
    expect(document.body.classList.contains('huf-deskai-docked')).toBe(false);
  });

  it('ignores invalid modes and restores the persisted mode on init', () => {
    L().set('bogus');
    expect(L().get()).toBe('float');
    localStorage.setItem('huf_deskai_layout', 'dock');
    mount();
    expect(L().get()).toBe('dock');
  });

  it('collapses to a rail and expands again', () => {
    panel.hidden = false;
    L().set('dock');
    L().toggleCollapse();
    expect(document.body.classList.contains('huf-deskai-docked-rail')).toBe(true);
    expect(document.body.classList.contains('huf-deskai-docked')).toBe(false);
    expect((root.querySelector('.huf-deskai-rail') as HTMLElement).hidden).toBe(false);
    L().toggleCollapse();
    expect(document.body.classList.contains('huf-deskai-docked')).toBe(true);
  });

  it('does not reflow Desk while the panel is closed', async () => {
    panel.hidden = true;
    L().set('dock');
    expect(document.body.classList.contains('huf-deskai-docked')).toBe(false);
    panel.hidden = false;
    await vi.waitFor(() => expect(document.body.classList.contains('huf-deskai-docked')).toBe(true));
  });

  it('Escape exits focus back to the previous mode and reports consumption', () => {
    panel.hidden = false;
    L().set('dock');
    L().set('focus');
    expect(L().handleEscape()).toBe(true);
    expect(L().get()).toBe('dock');
    expect(L().handleEscape()).toBe(false);
  });

  it('Ctrl+Shift+. toggles dock', () => {
    const fire = () => document.dispatchEvent(new KeyboardEvent('keydown', { key: '.', ctrlKey: true, shiftKey: true, bubbles: true }));
    fire();
    expect(L().get()).toBe('dock');
    fire();
    expect(L().get()).toBe('float');
  });

  it('dock behaves as focus on mobile without changing the saved mode', () => {
    Object.defineProperty(window, 'innerWidth', { value: 500, configurable: true });
    panel.hidden = false;
    L().set('dock');
    expect(L().get()).toBe('dock');
    expect(root.classList.contains('huf-deskai-mode-focus')).toBe(true);
    expect(document.body.classList.contains('huf-deskai-docked')).toBe(false);
  });
});
