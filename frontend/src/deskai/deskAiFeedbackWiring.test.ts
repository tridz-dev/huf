// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any -- loose fetch/payload doubles for an untyped Desk script */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const raw = (import.meta.glob('../../../huf/public/js/{huf_deskai.bundle,deskai/steer_client,deskai/activity,deskai/render_loader,deskai/result_card,deskai/history_panel}.js', {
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
  for (const name of ['steer_client.js', 'activity.js', 'render_loader.js', 'result_card.js', 'history_panel.js', 'huf_deskai.bundle.js']) new Function(src(name))();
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

const OLD_SERVER_APPROVED = { status: 'approved', plan: '## Plan\n1. Make a page', plan_first: true, approved: true, revision: 1 };
const PLAN = { status: 'proposed', plan: '## Plan\n1. Make a page', plan_first: true, approved: false, revision: 1 };

describe('DeskAI plan gate and run discovery regressions', () => {
  it('approval is one-shot on the client: a later normal turn does not turn Plan first back on', async () => {
    let served: any = { status: 'off', plan: '', plan_first: false, approved: false, revision: 0 };
    setup({
      'huf.ai.deskai.modes.plan_gate.get_plan_state': () => served,
      'huf.ai.deskai.modes.plan_gate.note_prompt': (b) => (/plan first/i.test(b.prompt) ? (served = { ...PLAN, status: 'needed', plan: '' }) : served),
      'huf.ai.deskai.modes.plan_gate.set_plan_first': (b) => (served = { ...served, plan_first: !!b.enabled }),
      // a server that still reports plan_first with status approved must not re-arm the client
      'huf.ai.deskai.modes.plan_gate.approve_plan': () => (served = OLD_SERVER_APPROVED),
    });
    runRow = { name: 'r1', status: 'Success', response: 'Plan ready.' };
    await submit('plan first, then build a page');
    await vi.waitFor(() => expect(btn(/Plan first/).getAttribute('aria-pressed')).toBe('true'));
    realtime['conversation:c1']({ type: 'plan_proposed', ...PLAN });
    await vi.waitFor(() => expect(btn(/^Approve$/)).toBeTruthy());
    await vi.waitFor(() => expect((root().querySelector('.huf-deskai-send') as HTMLButtonElement).disabled).toBe(false));
    btn(/^Approve$/).click();
    await vi.waitFor(() => expect(used('run_agent_sync_chat')).toHaveLength(2));
    await vi.waitFor(() => expect((root().querySelector('.huf-deskai-send') as HTMLButtonElement).disabled).toBe(false));
    expect(btn(/Plan first/).getAttribute('aria-pressed')).toBe('false');
    const before = used('set_plan_first').length;
    await submit('now add a search box');
    await vi.waitFor(() => expect(used('run_agent_sync_chat')).toHaveLength(3));
    expect(btn(/Plan first/).getAttribute('aria-pressed')).toBe('false');
    expect(used('set_plan_first').length).toBe(before);
    await vi.waitFor(() => expect((root().querySelector('.huf-deskai-send') as HTMLButtonElement).disabled).toBe(false));
    await submit('and a footer');
    await vi.waitFor(() => expect(used('run_agent_sync_chat')).toHaveLength(4));
    expect(btn(/Plan first/).getAttribute('aria-pressed')).toBe('false');
    expect(used('set_plan_first').length).toBe(before);
  });

  it('never attaches to a run that existed before the message was sent', async () => {
    setup({
      'huf.ai.chat_api.run_agent_sync_chat': () => new Promise(() => {}), // the server answers late
    });
    const runLists: any[] = [];
    const RUNS = [{ name: 'old-run', creation: '2026-01-01 10:00:00.000001' }, { name: 'new-run', creation: '2026-01-01 10:05:00.000001' }];
    handlers['frappe.client.get_list'] = (b) => {
      if (b.doctype === 'Agent Tool Call') return [];
      if (b.doctype === 'Agent Run' && b.fields?.includes('creation')) return [RUNS[0]]; // pre-send: the newest existing run
      if (b.doctype === 'Agent Run' && b.fields?.length === 1) {
        runLists.push(b.filters);
        const after = b.filters.creation?.[1];
        // the old run is still unfinished; only a creation filter keeps it from being picked
        return RUNS.filter((r) => !after || r.creation > after).map((r) => ({ name: r.name }));
      }
      return [{ name: 'new-run', status: 'Running', response: '' }];
    };
    await submit('build it');
    await vi.waitFor(() => expect(area()!.placeholder).toContain('Guide'));
    await submit('use blue');
    await vi.waitFor(() => expect(used('send_guidance')).toHaveLength(1));
    expect(used('send_guidance')[0].body.run_id).toBe('new-run');
    expect(runLists.some((f) => f.creation?.[0] === '>' && f.creation[1] === RUNS[0].creation)).toBe(true);
  });

  it('a go-ahead that cannot start (assistant still busy) offers Retry instead of vanishing', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      setup({ 'huf.ai.deskai.modes.plan_gate.approve_plan': () => ({ ...PLAN, status: 'approved', approved: true, plan_first: false }) });
      runRow = { name: 'r1', status: 'Running', response: '' }; // the first turn never finishes
      await submit('plan first please');
      await vi.waitFor(() => expect(used('run_agent_sync_chat')).toHaveLength(1));
      realtime['conversation:c1']({ type: 'plan_proposed', ...PLAN });
      await vi.waitFor(() => expect(btn(/^Approve$/)).toBeTruthy());
      btn(/^Approve$/).click();
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-plan-status')!.textContent).toContain('Approved'));
      await vi.advanceTimersByTimeAsync(25000);
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-plan-retry:not([hidden])')).toBeTruthy());
      expect(root().querySelector('.huf-deskai-plan-status')!.textContent).toContain('still busy');
      expect(used('run_agent_sync_chat')).toHaveLength(1);
      // the next ordinary message is still gated normally (no stale "approving" flag)
      runRow = { name: 'r1', status: 'Success', response: 'ok' };
      await vi.waitFor(() => expect((root().querySelector('.huf-deskai-send') as HTMLButtonElement).disabled).toBe(false));
      (root().querySelector('.huf-deskai-plan-retry') as HTMLButtonElement).click();
      await vi.waitFor(() => expect(used('run_agent_sync_chat')).toHaveLength(2));
      expect(used('run_agent_sync_chat')[1].body.prompt).toBe('Plan approved — go ahead');
    } finally { vi.useRealTimers(); }
  });

  it('shows plan mode clearly: filled toggle with a check, a banner and the plan placeholder', async () => {
    setup({ 'huf.ai.deskai.modes.plan_gate.note_prompt': () => ({ ...PLAN, status: 'needed', plan: '' }) });
    runRow = { name: 'r1', status: 'Success', response: 'ok' };
    await vi.waitFor(() => expect(btn(/Plan first/)).toBeTruthy());
    expect((root().querySelector('.huf-deskai-planmode') as HTMLElement).hidden).toBe(true);
    btn(/Plan first/).click();
    await vi.waitFor(() => expect(btn(/Plan first/).classList.contains('is-on')).toBe(true));
    expect(btn(/Plan first/).querySelector('.huf-deskai-planfirst-check')).toBeTruthy();
    const banner = root().querySelector('.huf-deskai-planmode') as HTMLElement;
    expect(banner.hidden).toBe(false);
    expect(banner.textContent).toContain('nothing is built until you approve');
    expect(area()!.placeholder).toBe('Reply or edit the plan…');
  });

  it('collapses the finished timeline behind a summary and announces guidance state changes', async () => {
    setup();
    toolRows = [{ name: 't1', tool: 'deskai_get_context', status: 'Completed', tool_result: '{}' }];
    await submit('build a thing');
    await vi.waitFor(() => expect(area()!.placeholder).toContain('Guide'));
    await submit('use blue');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-guidance')).toBeTruthy());
    const state = root().querySelector('.huf-deskai-guidance-state') as HTMLElement;
    expect(state.getAttribute('role')).toBe('status');
    expect(state.getAttribute('aria-live')).toBe('polite');
    runRow = { name: 'r1', status: 'Success', response: 'done' };
    await vi.waitFor(() => expect(root().querySelector('details.huf-dsa-finished')).toBeTruthy());
    const finished = root().querySelector('details.huf-dsa-finished') as HTMLDetailsElement;
    expect(finished.open).toBe(false);
    expect(finished.querySelector('summary')!.textContent).toMatch(/1 step/);
  });

  describe('persisted guidance in history', () => {
    const history = (items: unknown[]) => ({ conversation: 'c1', items });
    const stored = [
      { type: 'message', role: 'user', content: 'build a thing', creation: '1' },
      { type: 'guidance', notes: ['use blue', 'add a footer'], run: 'r1', creation: '2' },
      { type: 'message', role: 'agent', content: 'done', creation: '3' },
    ];

    it('shows stored guidance as applied chips, never as the person\'s own prompts', async () => {
      localStorage.setItem('huf_deskai_conversation:u@example.com', 'c1');
      setup({ 'huf.ai.deskai.history.api.get_history': () => history(stored) });
      await vi.waitFor(() => expect(root().querySelectorAll('.huf-deskai-guidance')).toHaveLength(2));
      const chips = [...root().querySelectorAll('.huf-deskai-guidance')] as HTMLElement[];
      expect(chips.map((c) => c.querySelector('.huf-deskai-guidance-text')!.textContent)).toEqual(['use blue', 'add a footer']);
      for (const chip of chips) {
        expect(chip.dataset.state).toBe('applied');
        expect(chip.querySelector('.huf-deskai-guidance-label')!.textContent).toBe('Guidance');
        expect(chip.querySelector('.huf-deskai-guidance-state')!.textContent).toBe('Applied');
        expect(chip.dataset.run).toBe('r1');
      }
      const mine = [...root().querySelectorAll('.huf-deskai-voice-turn.you')].map((n) => n.textContent);
      expect(mine).toEqual(['You: build a thing']);
      expect(root().textContent).not.toContain('[User guidance]');
      localStorage.clear();
    });

    it('shows the same note sent twice as two chips', async () => {
      localStorage.setItem('huf_deskai_conversation:u@example.com', 'c1');
      const twice = [
        { type: 'guidance', notes: ['use blue'], run: 'r1', creation: '2' },
        { type: 'guidance', notes: ['use blue'], run: 'r1', creation: '3' },
      ];
      setup({ 'huf.ai.deskai.history.api.get_history': () => history(twice) });
      await vi.waitFor(() => expect(root().querySelectorAll('.huf-deskai-guidance')).toHaveLength(2));
      localStorage.clear();
    });

    it('opening a stored thread over a live one leaves one chip per note, not a live copy plus a stored copy', async () => {
      setup({
        'huf.ai.deskai.history.api.get_history': () => history(stored),
        'huf.ai.deskai.history.api.list_history': () => ({ items: [{ name: 'c2', title: 'Earlier chat', last_activity: '2026-01-01 10:00:00' }] }),
      });
      await submit('build a thing');
      await vi.waitFor(() => expect(area()!.placeholder).toContain('Guide'));
      await submit('use blue');
      realtime['conversation:c1']({ type: 'guidance_applied', agent_run_id: 'r1', count: 1 });
      await vi.waitFor(() => expect((root().querySelector('.huf-deskai-guidance') as HTMLElement).dataset.state).toBe('applied'));
      (root().querySelector('.huf-dh-open') as HTMLElement).click();
      await vi.waitFor(() => expect(root().querySelector('.huf-dh-item')).toBeTruthy());
      (root().querySelector('.huf-dh-item') as HTMLElement).click();
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-guidance.is-history')).toBeTruthy());
      const texts = [...root().querySelectorAll('.huf-deskai-guidance-text')].map((n) => n.textContent);
      expect(texts).toEqual(['use blue', 'add a footer']);
      expect((window as any).hufDeskaiSteer.getChips()).toHaveLength(0);
    });
  });

  describe('reloaded proposals', () => {
    const proposed = {
      version: 1, status: 'proposed', applied: false, kind: 'web_page_create', approval_id: 'ap2',
      review: { title: 'Hello', route: 'hello', published: false, values: {} },
      confirm: { method: 'huf.ai.deskai.webpage_action_api.confirm_web_page_create', payload: { approval_id: 'ap2' } },
    };
    const thread = (live: boolean) => ({
      conversation: 'c1',
      items: [
        { type: 'message', role: 'user', content: 'make a page', creation: '1' },
        { type: 'tool', tool: 'deskai_propose', name: 't1', creation: '2', proposal_live: live,
          result: live ? proposed : { ...proposed, confirm: undefined, approval_id: undefined } },
        { type: 'message', role: 'agent', content: 'I drafted the page. Review the card and press Apply to create it.', creation: '3' },
      ],
    });

    it('restores the actionable card while the approval is still valid', async () => {
      localStorage.setItem('huf_deskai_conversation:u@example.com', 'c1');
      setup({ 'huf.ai.deskai.history.api.get_history': () => thread(true) });
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-inline-card')).toBeTruthy());
      expect(btn(/Create unpublished/)).toBeTruthy();
      expect(root().textContent).not.toContain('Ask again to apply it');
      localStorage.clear();
    });

    it('points at the re-ask, not at a card that is not there, once the approval is gone', async () => {
      localStorage.setItem('huf_deskai_conversation:u@example.com', 'c1');
      setup({ 'huf.ai.deskai.history.api.get_history': () => thread(false) });
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-history-note')).toBeTruthy());
      expect(root().querySelector('.huf-deskai-inline-card')).toBeNull();
      expect(root().textContent).toContain('Ask again to apply it');
      expect(root().textContent).not.toMatch(/Review the card|press Apply/i);
      expect(root().textContent).toContain('I drafted the page');
      localStorage.clear();
    });
  });

  it('moves focus to the plan heading when a plan appears', async () => {
    setup();
    await submit('plan a thing');
    await vi.waitFor(() => expect(area()!.placeholder).toContain('Guide'));
    realtime['conversation:c1']({ type: 'plan_proposed', plan: '1. Do it', status: 'proposed', plan_first: true, approved: false, revision: 1 });
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-plan')).toBeTruthy());
    await vi.waitFor(() => expect(document.activeElement?.className).toContain('huf-deskai-plan-title'));
    expect(document.activeElement?.tagName).toBe('H3');
  });

  it('starting a new chat releases the running turn: activity stopped, chips and plan state reset', async () => {
    setup();
    await submit('build a thing');
    await vi.waitFor(() => expect(area()!.placeholder).toContain('Guide'));
    await submit('use blue');
    await vi.waitFor(() => expect((window as any).hufDeskaiSteer.getChips()).toHaveLength(1));
    const stop = vi.spyOn((window as any).hufDeskaiActivity, 'create');
    expect(root().querySelector('.huf-dsa-bar')).toBeTruthy();
    const before = Object.keys(listeners).length;
    (root().querySelector('[aria-label="New chat"]') as HTMLButtonElement).click();
    expect((window as any).hufDeskaiSteer.getChips()).toHaveLength(0);
    expect(root().querySelector('.huf-deskai-working')).toBeNull();
    expect(root().querySelector('.huf-dsa-bar')).toBeNull();
    expect(listeners['conversation:c1'] ?? []).toHaveLength(0); // the activity socket is released
    expect(before).toBeGreaterThan(0);
    stop.mockRestore();
  });

  it('puts the short answer above the proposal card it summarises', async () => {
    setup();
    const proposal = {
      version: 1, status: 'proposed', applied: false, kind: 'app_blueprint_create', approval_id: 'ap1',
      artifact: { kind: 'record' }, review: { title: 'Library', expires_at: Math.floor(Date.now() / 1000) + 600, remaining_seconds: 600 },
      confirm: { method: 'huf.ai.deskai.app_builder.api.confirm_app_blueprint', payload: {
        version: 1, context: { version: 1, context_id: 'desk', site: 'site.test', user: 'u@example.com', route: 'Form/Note/n1', doctype: 'Workspace', docname: 'Library', modified: 'new' },
        action: { version: 1, kind: 'app_blueprint_create', target: { doctype: 'Workspace', docname: 'Library' }, args: { blueprint: { title: 'Library' } }, context_id: 'desk', expected_revision: 'new', idempotency_key: 'build-1' }, approval_id: 'ap1',
      } },
    };
    toolRows = [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }];
    runRow = { name: 'r1', status: 'Success', response: 'ok' };
    await submit('create app');
    await vi.waitFor(() => expect(btn(/Create app/)).toBeTruthy());
    await vi.waitFor(() => expect(root().textContent).toContain('Proposal ready'));
    const answer = [...root().querySelectorAll('.huf-deskai-voice-turn.assistant')].find((n) => /Proposal ready/.test(n.textContent ?? ''))!;
    const card = root().querySelector('.huf-deskai-inline-card')!;
    expect(answer.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
