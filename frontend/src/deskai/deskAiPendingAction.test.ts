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
      settings: { version: 1, enabled: true, default_agent: 'Desk', allowed_actions: [], launcher_position: 'Bottom Right', launcher_style: 'Icon Only', voice_enabled: false,
        agent_display: { title: 'Happiol assistant', icon: 'square-asterisk', placeholder: 'Ask the Happiol assistant', color: '' } },
      context: b.context,
    }),
    'frappe.client.insert': () => ({ name: 'c1' }),
    'huf.ai.chat_api.run_agent_sync_chat': () => ({ conversation_id: 'c1', agent_run_id: 'r1' }),
    'huf.ai.deskai.tools.session.set_conversation_context': () => ({}),
    'huf.ai.deskai.pending_actions.state': () => ({ status: 'pending' }),
    'huf.ai.deskai.pending_actions.resolve': (b) => (b.decision === 'approve' ? { status: 'done', result: { message: 'Journey JRN-1 is live.' } } : { status: 'cancelled' }),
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
const PENDING = { name: 't1', tool: 'happiol_make_journey_live', status: 'Completed', tool_result: JSON.stringify({
  status: 'confirmation_required',
  pending_action: { id: 'PA-1', title: 'Make journey live', summary: 'Make JRN-1 live.', details: [{ label: 'Journey', value: 'JRN-1' }], approve_label: 'Make live' },
}) };

beforeEach(() => { vi.spyOn(console, 'debug').mockImplementation(() => {}); vi.useFakeTimers({ shouldAdvanceTime: true }); });
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); document.body.replaceChildren(); });

async function sendAndGetCard() {
  setup(() => [PENDING]);
  await vi.waitFor(() => expect(root()).toBeTruthy());
  const input = root().querySelector('.huf-deskai-composer textarea') as HTMLTextAreaElement;
  input.value = 'make it live';
  (root().querySelector('.huf-deskai-composer') as HTMLFormElement).dispatchEvent(new Event('submit', { cancelable: true }));
  await vi.waitFor(() => expect(root().querySelector('.huf-deskai-pending-card')).toBeTruthy());
  const card = root().querySelector('.huf-deskai-pending-card') as HTMLElement;
  await vi.waitFor(() => expect(card.dataset.state || (card.querySelector('.huf-deskai-pending-actions') as HTMLElement).hidden === false).toBeTruthy());
  return card;
}

async function cardWithState(state: unknown) {
  setup(() => [PENDING]);
  handlers['huf.ai.deskai.pending_actions.state'] = () => state;
  await vi.waitFor(() => expect(root()).toBeTruthy());
  const input = root().querySelector('.huf-deskai-composer textarea') as HTMLTextAreaElement;
  input.value = 'make it live';
  (root().querySelector('.huf-deskai-composer') as HTMLFormElement).dispatchEvent(new Event('submit', { cancelable: true }));
  await vi.waitFor(() => expect(root().querySelector('.huf-deskai-pending-card')?.getAttribute('data-state')).toBeTruthy());
  return root().querySelector('.huf-deskai-pending-card') as HTMLElement;
}

describe('DeskAI agent branding', () => {
  it('shows the resolved agent title, icon and placeholder instead of Huf AI', async () => {
    setup(() => []);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    expect(root().querySelector('.huf-deskai-header h2')?.textContent).toBe('Happiol assistant');
    expect(root().querySelector('.huf-deskai-avatar')?.getAttribute('data-icon')).toBe('square-asterisk');
    expect(root().querySelector('.huf-deskai-launcher')?.getAttribute('aria-label')).toBe('Open Happiol assistant');
    const input = root().querySelector('.huf-deskai-composer textarea') as HTMLTextAreaElement;
    expect(input.placeholder).toBe('Ask the Happiol assistant');
    expect(document.body.innerHTML).not.toContain('Huf AI');
  });
});

describe('DeskAI pending action card', () => {
  it('renders Approve / Cancel and approves the stored action by id for this conversation', async () => {
    const card = await sendAndGetCard();
    expect(card.textContent).toContain('Make JRN-1 live.');
    expect(card.textContent).toContain('JRN-1');
    (card.querySelector('.huf-deskai-pending-approve') as HTMLButtonElement).click();
    await vi.waitFor(() => expect(card.dataset.state).toBe('done'));
    const sent = calls.find((c) => c.method === 'resolve');
    expect(sent?.body).toEqual({ action_id: 'PA-1', decision: 'approve', conversation_id: 'c1' });
    expect(card.textContent).toContain('Journey JRN-1 is live.');
    expect((card.querySelector('.huf-deskai-pending-actions') as HTMLElement).hidden).toBe(true);
  });

  it('shows a refusal from the action as failed, not done', async () => {
    const card = await sendAndGetCard();
    handlers['huf.ai.deskai.pending_actions.resolve'] = () => ({ status: 'failed', message: 'This caller may not use this action.' });
    (card.querySelector('.huf-deskai-pending-approve') as HTMLButtonElement).click();
    await vi.waitFor(() => expect(card.dataset.state).toBe('failed'));
    expect(card.textContent).toContain('This caller may not use this action.');
  });

  it('cancel sends a cancel decision and runs nothing', async () => {
    const card = await sendAndGetCard();
    (card.querySelector('.huf-deskai-pending-cancel') as HTMLButtonElement).click();
    await vi.waitFor(() => expect(card.dataset.state).toBe('cancelled'));
    expect(calls.filter((c) => c.method === 'resolve').map((c) => c.body.decision)).toEqual(['cancel']);
  });

  it('a card already resolved shows its outcome and no live buttons (re-rendered from history)', async () => {
    const card = await cardWithState({ status: 'resolved', outcome: { status: 'done', result: { message: 'Journey JRN-1 is live.' } } });
    expect(card.dataset.state).toBe('done');
    expect(card.textContent).toContain('Journey JRN-1 is live.');
    expect((card.querySelector('.huf-deskai-pending-actions') as HTMLElement).hidden).toBe(true);
    expect(calls.filter((c) => c.method === 'resolve')).toEqual([]);
  });

  it('an expired card says so instead of offering buttons', async () => {
    const card = await cardWithState({ status: 'expired' });
    expect(card.dataset.state).toBe('expired');
    expect(card.textContent).toContain('This approval has expired. Ask the assistant again.');
    expect((card.querySelector('.huf-deskai-pending-actions') as HTMLElement).hidden).toBe(true);
  });
});
