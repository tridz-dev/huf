// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const js = import.meta.glob('../../../huf/public/js/deskai/history_panel.js', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const css = readFileSync(resolve(process.cwd(), '../huf/public/css/deskai_history.css'), 'utf8');
const hooks = readFileSync(resolve(process.cwd(), '../huf/hooks.py'), 'utf8');
const api = () => (window as any).hufDeskaiHistory;

beforeAll(() => { (0, eval)(Object.values(js)[0]); });
beforeEach(() => { document.body.innerHTML = ''; localStorage.clear(); api().destroy(); });

const ITEMS = [
  { name: 'C1', title: 'Summarize this student', last_activity: '2026-01-01 10:00:00', timestamp: Date.now() / 1000 - 300, context: { doctype: 'Student', docname: 'STU-1' } },
  { name: 'C2', title: 'List overdue fees', last_activity: '2026-01-01 09:00:00', timestamp: Date.now() / 1000 - 7200, context: { route: 'List/Fees/List' } },
];

function panel() {
  document.body.innerHTML = '<section id="p"><header id="h"><div>title</div><button class="huf-deskai-close">Close</button></header></section>';
  return document.getElementById('h') as HTMLElement;
}
const flush = () => new Promise((r) => setTimeout(r, 0));

describe('hufDeskaiHistory helpers', () => {
  it('formats relative time from the absolute timestamp', () => {
    const now = Date.now();
    expect(api().relativeTime({ timestamp: now / 1000 - 10 }, now)).toBe('Just now');
    expect(api().relativeTime({ timestamp: now / 1000 - 300 }, now)).toBe('5m ago');
    expect(api().relativeTime({ timestamp: now / 1000 - 7300 }, now)).toBe('2h ago');
    expect(api().relativeTime({ timestamp: now / 1000 - 86400 * 3 }, now)).toBe('3d ago');
    expect(api().relativeTime({}, now)).toBe('');
  });
  it('labels the context', () => {
    expect(api().contextLabel({ doctype: 'Student', docname: 'STU-1' })).toBe('Student STU-1');
    expect(api().contextLabel({ route: 'List/Fees/List' })).toBe('List Fees');
    expect(api().contextLabel(null)).toBe('');
  });
  it('filters by title and context, case-insensitively', () => {
    expect(api().filterItems(ITEMS, 'FEES').map((i: any) => i.name)).toEqual(['C2']);
    expect(api().filterItems(ITEMS, 'stu-1').map((i: any) => i.name)).toEqual(['C1']);
    expect(api().filterItems(ITEMS, '  ')).toHaveLength(2);
  });
  it('keeps the conversation id per user', () => {
    api().saveId('a@x.test', 'C1');
    api().saveId('b@x.test', 'C9');
    expect(api().loadId('a@x.test')).toBe('C1');
    expect(api().loadId('b@x.test')).toBe('C9');
    api().saveId('a@x.test', null);
    expect(api().loadId('a@x.test')).toBeNull();
  });
});

describe('hufDeskaiHistory popover', () => {
  it('adds New chat and History buttons before Close', () => {
    api().mount(panel(), { fetchList: async () => [], onPick: vi.fn(), onNew: vi.fn() });
    const kids = [...document.getElementById('h')!.children].map((c) => c.className);
    expect(kids[1]).toContain('huf-dh-actions');
    expect(kids[2]).toContain('huf-deskai-close');
    expect(document.querySelector('.huf-dh-new')?.getAttribute('aria-label')).toBe('New chat');
    expect(document.querySelector('.huf-dh-open')?.getAttribute('aria-label')).toBe('Chat history');
  });
  it('lists chats, filters them and loads the one clicked', async () => {
    const onPick = vi.fn();
    api().mount(panel(), { fetchList: async () => ITEMS, onPick, onNew: vi.fn(), activeId: () => 'C2' });
    (document.querySelector('.huf-dh-open') as HTMLElement).click();
    await flush();
    const rows = document.querySelectorAll('.huf-dh-item');
    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('Summarize this student');
    expect(rows[0].textContent).toContain('Student STU-1');
    expect(rows[1].classList.contains('is-active')).toBe(true);
    const search = document.querySelector('.huf-dh-search input') as HTMLInputElement;
    search.value = 'overdue';
    search.dispatchEvent(new Event('input'));
    expect(document.querySelectorAll('.huf-dh-item')).toHaveLength(1);
    (document.querySelector('.huf-dh-item') as HTMLElement).click();
    expect(onPick).toHaveBeenCalledWith('C2');
    expect((document.querySelector('.huf-dh-sheet') as HTMLElement).hidden).toBe(true);
  });
  it('shows empty and error states', async () => {
    api().mount(panel(), { fetchList: async () => [], onPick: vi.fn(), onNew: vi.fn() });
    (document.querySelector('.huf-dh-open') as HTMLElement).click();
    await flush();
    expect(document.querySelector('.huf-dh-empty')?.textContent).toBe('No earlier chats yet.');
    api().mount(panel(), { fetchList: async () => { throw new Error('x'); }, onPick: vi.fn(), onNew: vi.fn() });
    (document.querySelector('.huf-dh-open') as HTMLElement).click();
    await flush();
    expect(document.querySelector('.huf-dh-empty')?.textContent).toBe('Could not load your chats.');
  });
  it('New chat calls back and Escape closes the sheet first', async () => {
    const onNew = vi.fn();
    api().mount(panel(), { fetchList: async () => ITEMS, onPick: vi.fn(), onNew });
    (document.querySelector('.huf-dh-new') as HTMLElement).click();
    expect(onNew).toHaveBeenCalled();
    expect(api().handleEscape()).toBe(false);
    (document.querySelector('.huf-dh-open') as HTMLElement).click();
    await flush();
    expect(api().handleEscape()).toBe(true);
    expect(document.querySelector('.huf-dh-open')?.getAttribute('aria-expanded')).toBe('false');
  });
});

describe('wiring', () => {
  it('ships the stylesheet and script through hooks', () => {
    expect(hooks).toContain('/assets/huf/css/deskai_history.css');
    expect(hooks).toContain('/assets/huf/js/deskai/history_panel.js');
    expect(css).toContain('.huf-dh-sheet');
  });
  it('the bundle wires New chat, restore and read-only history cards', () => {
    const bundle = readFileSync(resolve(process.cwd(), '../huf/public/js/huf_deskai.bundle.js'), 'utf8');
    expect(bundle).toContain('huf.ai.deskai.history.api.get_history');
    expect(bundle).toContain('restoreConversation()');
    expect(bundle).toContain("querySelector('.huf-deskai-undo')?.remove()");
    expect(bundle).toContain('saveConversationId(created.name)');
  });
});
