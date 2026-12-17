// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any -- loose fetch/payload doubles for an untyped Desk script */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const raw = (import.meta.glob('../../../huf/public/js/{huf_deskai.bundle,deskai/steer_client,deskai/activity,deskai/render_loader,deskai/result_card}.js', {
  query: '?raw', import: 'default', eager: true,
}) as Record<string, string>);
const src = (name: string) => raw[Object.keys(raw).find((k) => k.endsWith(name))!];

type Call = { method: string; body: any };
let calls: Call[];
let handlers: Record<string, (body: any) => unknown>;
const listeners: Record<string, Array<(data: any) => void>> = {};
const realtime = new Proxy({} as Record<string, (data: any) => void>, {
  get: (_t, name: string) => (listeners[name]?.length ? (data: any) => listeners[name].slice().forEach((fn) => fn(data)) : undefined),
});
let toolRows: any[];
let runRow: any;

function setup(extra: Record<string, (b: any) => unknown> = {}) {
  for (const key of Object.keys(listeners)) delete listeners[key];
  toolRows = [];
  runRow = { name: 'r1', status: 'Running', response: '' };
  Object.assign(window, {
    cur_frm: { doctype: 'Note', doc: { name: 'n1', modified: '2026-01-01 10:00:00' }, is_dirty: () => false, reload_doc: vi.fn() },
    frappe: {
      boot: { site_name: 'site.test' },
      session: { user: 'u@example.com' },
      csrf_token: 'tok',
      get_route: () => ['Form', 'Note', 'n1'],
      set_route: () => {},
      router: { on: () => {} },
      model: { user_settings: { save: () => {} } },
      realtime: {
        on: (n: string, fn: (d: any) => void) => { (listeners[n] ||= []).push(fn); },
        off: (n: string, fn: (d: any) => void) => { listeners[n] = (listeners[n] || []).filter((f) => f !== fn); },
      },
    },
  });
  calls = [];
  handlers = {
    'huf.ai.deskai.runtime_api.bootstrap': (b) => ({
      settings: { version: 1, enabled: true, default_agent: 'Desk', allowed_actions: [], launcher_position: 'Bottom Right', launcher_style: 'Icon Only', voice_enabled: false },
      context: b.context,
    }),
    'frappe.client.insert': () => ({ name: 'c1' }),
    'huf.ai.chat_api.run_agent_sync_chat': () => ({ conversation_id: 'c1', agent_run_id: 'r1' }),
    'huf.ai.deskai.tools.session.set_conversation_context': () => ({}),
    'huf.ai.deskai.modes.plan_gate.get_plan_state': () => ({ status: 'off', plan: '', plan_first: false, approved: false, revision: 0 }),
    'huf.ai.deskai.modes.plan_gate.note_prompt': () => ({ status: 'off', plan: '', plan_first: false, approved: false, revision: 0 }),
    'huf.ai.deskai.steer.send_guidance': () => ({ queued: true }),
    'frappe.client.get_list': (b) => (b.doctype === 'Agent Tool Call' ? toolRows : [runRow]),
    ...extra,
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
  for (const name of ['steer_client.js', 'activity.js', 'render_loader.js', 'result_card.js', 'huf_deskai.bundle.js']) new Function(src(name))();
}

const root = () => document.getElementById('huf-deskai-root') as HTMLElement;
const btn = (re: RegExp) => [...root().querySelectorAll('button')].find((b) => re.test(b.textContent ?? '')) as HTMLButtonElement;
const area = () => root()?.querySelector('.huf-deskai-composer textarea') as HTMLTextAreaElement | null;
async function submit(text: string) {
  await vi.waitFor(() => expect(area()).toBeTruthy());
  area()!.value = text;
  root().querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
}
const used = (method: string) => calls.filter((c) => c.method === method);

beforeEach(() => { vi.spyOn(console, 'debug').mockImplementation(() => {}); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); document.body.replaceChildren(); });

describe('DeskAI build-time feedback wiring', () => {
  it('shows a status line at once, then the live status bar and timeline', async () => {
    setup();
    await submit('build a thing');
    expect(root().querySelector('.huf-deskai-working')!.textContent).toContain('Understanding your request');
    await vi.waitFor(() => expect(root().querySelector('.huf-dsa-bar')).toBeTruthy());
    expect(root().querySelector('.huf-dsa-timeline')).toBeTruthy();
    expect(realtime['conversation:c1']).toBeTypeOf('function');
  });

  it('keeps the composer open for guidance while a run is active and flips the chip to Applied', async () => {
    setup();
    await submit('build a thing');
    await vi.waitFor(() => expect(area()!.placeholder).toBe('Guide the agent while it works…'));
    expect(btn(/^Stop/)).toBeUndefined();
    const send = root().querySelector('.huf-deskai-send') as HTMLButtonElement;
    expect(send.disabled).toBe(false);
    expect(send.getAttribute('aria-label')).toBe('Send guidance');
    await submit('use a blue theme');
    await vi.waitFor(() => expect(used('send_guidance')).toHaveLength(1));
    expect(used('send_guidance')[0].body).toEqual({ run_id: 'r1', text: 'use a blue theme' });
    expect(used('run_agent_sync_chat')).toHaveLength(1);
    const chip = () => root().querySelector('.huf-deskai-guidance') as HTMLElement;
    expect(chip().dataset.state).toBe('queued');
    realtime['conversation:c1']({ type: 'guidance_applied', agent_run_id: 'r1', count: 1 });
    await vi.waitFor(() => expect(chip().dataset.state).toBe('applied'));
    expect(chip().textContent).toContain('Applied');
  });

  it('marks guidance failed with a retry hint when the server refuses it', async () => {
    setup({ 'huf.ai.deskai.steer.send_guidance': () => ({ ok: false, data: { exception: 'The turn already ended' } }) });
    await submit('build a thing');
    await vi.waitFor(() => expect(area()!.placeholder).toContain('Guide'));
    await submit('too late');
    await vi.waitFor(() => expect((root().querySelector('.huf-deskai-guidance') as HTMLElement).dataset.state).toBe('failed'));
    expect(root().querySelector('.huf-deskai-guidance')!.textContent).toContain('Send it again');
  });

  it('turns plan-first on by detection and shows a plan card that never auto-executes', async () => {
    const plan = { status: 'proposed', plan: '## Plan\n1. Make a page', plan_first: true, approved: false, revision: 1 };
    setup({
      'huf.ai.deskai.modes.plan_gate.note_prompt': () => ({ ...plan, status: 'needed', plan: '' }),
      'huf.ai.deskai.modes.plan_gate.approve_plan': () => ({ ...plan, status: 'approved', approved: true }),
    });
    runRow = { name: 'r1', status: 'Success', response: 'Plan ready.' };
    await submit('plan first, then build a page');
    await vi.waitFor(() => expect(btn(/Plan first/).getAttribute('aria-pressed')).toBe('true'));
    realtime['conversation:c1']({ type: 'plan_proposed', ...plan });
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-plan')).toBeTruthy());
    expect(root().querySelector('.huf-deskai-plan')!.textContent).toContain('Make a page');
    expect(used('approve_plan')).toHaveLength(0);
    expect(used('run_agent_sync_chat')).toHaveLength(1);
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-send')).toBeTruthy());
    await vi.waitFor(() => expect((root().querySelector('.huf-deskai-send') as HTMLButtonElement).disabled).toBe(false));
    btn(/^Approve$/).click();
    await vi.waitFor(() => expect(used('approve_plan')).toHaveLength(1));
    await vi.waitFor(() => expect(used('run_agent_sync_chat'), JSON.stringify(calls.map((c) => c.method)) + root().textContent).toHaveLength(2));
    expect(used('run_agent_sync_chat')[1].body.prompt).toBe('Plan approved — go ahead');
  });

  it('edits a plan inline before approval and can reject it', async () => {
    const plan = { status: 'proposed', plan: 'Original plan', plan_first: true, approved: false, revision: 1 };
    setup({
      'huf.ai.deskai.modes.plan_gate.edit_plan': (b) => ({ ...plan, plan: b.plan, revision: 2 }),
      'huf.ai.deskai.modes.plan_gate.reject_plan': () => ({ ...plan }),
    });
    runRow = { name: 'r1', status: 'Success', response: 'ok' };
    await submit('plan first please');
    await vi.waitFor(() => expect(realtime['conversation:c1']).toBeTruthy());
    realtime['conversation:c1']({ type: 'plan_proposed', ...plan });
    await vi.waitFor(() => expect(btn(/^Edit$/)).toBeTruthy());
    btn(/^Edit$/).click();
    const editor = root().querySelector('.huf-deskai-plan-editor') as HTMLTextAreaElement;
    expect(editor.value).toBe('Original plan');
    editor.value = 'Better plan';
    btn(/Save changes/).click();
    await vi.waitFor(() => expect(used('edit_plan')).toHaveLength(1));
    await vi.waitFor(() => expect(root().textContent).toContain('Plan updated'));
    expect(used('edit_plan')[0].body).toEqual({ conversation: 'c1', plan: 'Better plan' });
    await vi.waitFor(() => expect(btn(/^Reject$/)).toBeTruthy());
    btn(/^Reject$/).click();
    await vi.waitFor(() => expect(used('reject_plan')).toHaveLength(1));
    expect(used('approve_plan')).toHaveLength(0);
  });

  it('renders the final answer as markdown, not stripped text', async () => {
    setup();
    runRow = { name: 'r1', status: 'Success', response: '**Done**\n\n| a | b |\n|---|---|\n| 1 | 2 |' };
    await submit('summarise');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-answer table')).toBeTruthy());
    expect(root().querySelector('.huf-deskai-answer strong:not(.huf-deskai-answer-label)')!.textContent).toBe('Done');
  });

  it('shows the result card when a queued build completes', async () => {
    setup({
      'huf.ai.deskai.app_builder.build_runs.get_app_build': () => ({ version: 1, status: 'Completed', done: 2, total: 2, title: 'Library' }),
      'huf.ai.deskai.app_builder.build_result.get_build_result': () => ({
        build_id: 'b1', status: 'Completed', title: 'Library', done: 2, total: 2,
        artefacts: [{ kind: 'doctype', name: 'Book', status: 'done' }, { kind: 'workspace', name: 'Library', status: 'done' }],
      }),
    });
    const outcome = { version: 1, status: 'queued', build_id: 'b1', title: 'Library' };
    const proposal = {
      version: 1, status: 'proposed', applied: false, kind: 'app_blueprint_create', approval_id: 'ap1',
      artifact: { kind: 'record' }, review: { title: 'Library', expires_at: Math.floor(Date.now() / 1000) + 600, remaining_seconds: 600 },
      confirm: { method: 'huf.ai.deskai.app_builder.api.confirm_app_blueprint', payload: {
        version: 1, context: { version: 1, context_id: 'desk', site: 'site.test', user: 'u@example.com', route: 'Form/Note/n1', doctype: 'Workspace', docname: 'Library', modified: 'new' },
        action: { version: 1, kind: 'app_blueprint_create', target: { doctype: 'Workspace', docname: 'Library' }, args: { blueprint: { title: 'Library' } }, context_id: 'desk', expected_revision: 'new', idempotency_key: 'build-1' }, approval_id: 'ap1',
      } },
    };
    toolRows = [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }];
    handlers['huf.ai.deskai.app_builder.api.confirm_app_blueprint'] = () => outcome;
    runRow = { name: 'r1', status: 'Success', response: 'ok' };
    await submit('create app');
    await vi.waitFor(() => expect(btn(/Create app/)).toBeTruthy());
    btn(/Create app/).click();
    await vi.waitFor(() => expect(root().querySelector('.huf-dr-card')).toBeTruthy());
    expect(root().querySelector('.huf-dr-card')!.textContent).toContain('Built 2 of 2 steps');
    expect([...root().querySelectorAll('.huf-dr-card a')].some((a) => a.getAttribute('target') === '_blank')).toBe(true);
  });
});
