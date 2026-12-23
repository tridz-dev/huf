// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any -- loose fetch/payload doubles for an untyped Desk script */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const sources = import.meta.glob('../../../huf/public/js/huf_deskai.bundle.js', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;
const bundle = Object.values(sources)[0];

type Call = { method: string; body: any };
const MOD = '2026-01-01 10:00:00';
const routes: any[][] = [];
const saved: any[] = [];
let calls: Call[];
let handlers: Record<string, (body: any) => unknown>;

function setup(toolRows: () => any[], route: string[] = ['Form', 'Note', 'n1']) {
  let current = route;
  calls = [];
  Object.assign(window, {
    cur_frm: { doctype: 'Note', doc: { name: 'n1', modified: MOD }, is_dirty: () => false, reload_doc: vi.fn() },
    frappe: {
      boot: { site_name: 'site.test' },
      session: { user: 'u@example.com' },
      csrf_token: 'tok',
      get_route: () => current,
      set_route: (...parts: string[]) => { routes.push(parts); current = parts; },
      router: { on: () => {} },
      model: { user_settings: { Note: { List: { sort_by: 'modified', sort_order: 'desc' } }, save: (...a: any[]) => saved.push(a) } },
    },
  });
  handlers = {
    'huf.ai.deskai.runtime_api.bootstrap': (b) => ({
      settings: { version: 1, enabled: true, default_agent: 'Desk', allowed_actions: [], launcher_position: 'Bottom Right', launcher_style: 'Icon Only', voice_enabled: false },
      context: b.context,
    }),
    'frappe.client.insert': () => ({ name: 'c1' }),
    'huf.ai.chat_api.run_agent_sync_chat': () => ({ conversation_id: 'c1', agent_run_id: 'r1' }),
    'huf.ai.deskai.tools.session.set_conversation_context': () => ({}),
    'frappe.client.get_list': (b) => (b.doctype === 'Agent Tool Call'
      ? toolRows()
      : [{ name: 'r1', status: 'Success', response: 'Done' }]),
  };
  vi.stubGlobal('fetch', async (url: string, init: { body: string }) => {
    const full = new URL(String(url), 'http://x').pathname.split('/').pop() as string;
    const body = JSON.parse(init.body);
    calls.push({ method: full.split('.').pop() as string, body });
    const out = handlers[full]?.(body) as any;
    if (out && out.ok === false) return { ok: false, json: async () => out.data };
    return { ok: true, json: async () => ({ message: out }) };
  });
  document.body.replaceChildren();
  new Function(bundle)();
}


const root = () => document.getElementById('huf-deskai-root') as HTMLElement;
const launcher = () => root().querySelector('.huf-deskai-launcher') as HTMLButtonElement;

beforeEach(() => { vi.spyOn(console, 'debug').mockImplementation(() => {}); vi.useFakeTimers({ shouldAdvanceTime: true }); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); document.body.replaceChildren(); });

describe('DeskAI launcher placement', () => {
  it('marks the root open (CSS hides the pill) while the panel is open and restores it on close', async () => {
    setup(() => []);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    expect(root().classList.contains('open')).toBe(false);
    launcher().click();
    expect(root().classList.contains('open')).toBe(true);
    (root().querySelector('.huf-deskai-close') as HTMLButtonElement).click();
    expect(root().classList.contains('open')).toBe(false);
  });

  it('is a labelled button with a tooltip hook, or a labelled pill for Icon + Label', async () => {
    setup(() => []);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    expect(launcher().tagName).toBe('BUTTON');
    expect(launcher().getAttribute('aria-label')).toBe('Open Huf assistant');
    expect(launcher().dataset.tip).toBe('Ask Huf');
    expect(launcher().classList.contains('huf-deskai-launcher--label')).toBe(false);
  });

  it('collapses to an icon while a list scrolls and restores after idle', async () => {
    setup(() => []);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    const list = document.createElement('div');
    list.className = 'result-container';
    document.body.append(list);
    list.dispatchEvent(new Event('scroll'));
    expect(root().classList.contains('scrolling')).toBe(true);
    vi.advanceTimersByTime(1000);
    expect(root().classList.contains('scrolling')).toBe(false);
  });

  it('ignores scrolling inside the assistant panel itself', async () => {
    setup(() => []);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    (root().querySelector('.huf-deskai-body') as HTMLElement).dispatchEvent(new Event('scroll'));
    expect(root().classList.contains('scrolling')).toBe(false);
  });

  it('uses the compact icon-only form on list routes', async () => {
    setup(() => [], ['List', 'Note', 'List']);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    expect(root().classList.contains('compact')).toBe(true);
  });

  it('keeps the full form on a record and hides itself on a Not permitted page', async () => {
    setup(() => []);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    expect(root().classList.contains('compact')).toBe(false);
    const page = document.createElement('div');
    page.className = 'page message-page';
    document.body.append(page);
    vi.advanceTimersByTime(700);
    expect(root().hidden).toBe(true);
    page.remove();
    vi.advanceTimersByTime(700);
    expect(root().hidden).toBe(false);
  });
});
