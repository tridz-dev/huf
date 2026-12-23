// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any -- loose fetch/payload doubles for an untyped Desk script */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const sources = import.meta.glob('../../../huf/public/js/huf_deskai.bundle.js', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;
const bundle = Object.values(sources)[0];
const resultSources = import.meta.glob('../../../huf/public/js/deskai/result_card.js', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const resultCardJs = Object.values(resultSources)[0];

type Call = { method: string; body: any };
let calls: Call[];
let handlers: Record<string, (body: any) => unknown>;
let routes: any[][];
let saved: any[];

const MOD = '2026-01-01 10:00:00';
const confirmPayload = { version: 1, approval_id: 'ap1', action: { kind: 'studio_draft_text' } };
const proposal = {
  version: 1, status: 'proposed', applied: false, kind: 'studio_draft_text', approval_id: 'ap1',
  artifact: { kind: 'draft_diff' }, review: { before_text: 'Old', after_text: 'New', target: { docname: 'pg' } },
  confirm: { method: 'huf.ai.deskai.studio_action_api.confirm_studio_draft', payload: confirmPayload },
};

function setup(toolRows: () => any[], route: string[] = ['Form', 'Note', 'n1'], settingsExtra: Record<string, unknown> = {}) {
  let current = route;
  routes = [];
  saved = [];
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
  calls = [];
  handlers = {
    'huf.ai.deskai.runtime_api.bootstrap': (b) => ({
      settings: { version: 1, enabled: true, default_agent: 'Desk', allowed_actions: [], launcher_position: 'Bottom Right', launcher_style: 'Icon Only', voice_enabled: false, ...settingsExtra },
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
const btn = (re: RegExp) => [...root().querySelectorAll('button')].find((b) => re.test(b.textContent ?? '')) as HTMLButtonElement;
async function say(text: string) {
  await vi.waitFor(() => expect(root()).toBeTruthy());
  const area = root().querySelector('textarea') as HTMLTextAreaElement;
  area.value = text;
  root().querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
}

beforeEach(() => { vi.spyOn(console, 'debug').mockImplementation(() => {}); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); document.body.replaceChildren(); });

describe('DeskAI inline conversation cards', () => {
  it('shows progress for a queued blueprint build and offers Resume after a failure', async () => {
    vi.spyOn(Date, 'now').mockImplementation(() => 1_000_000);
    const blueprintProposal = {
      version: 1, status: 'proposed', applied: false, kind: 'app_blueprint_create', approval_id: 'ap1',
      artifact: { kind: 'record' }, review: { title: 'Library Desk', expires_at: 1010, remaining_seconds: 10 },
      confirm: { method: 'huf.ai.deskai.app_builder.api.confirm_app_blueprint', payload: {
        version: 1, context: { version: 1, context_id: 'desk', site: 'site.test', user: 'u@example.com', route: 'Form/Note/n1', doctype: 'Workspace', docname: 'Library Desk', modified: 'new' },
        action: { version: 1, kind: 'app_blueprint_create', target: { doctype: 'Workspace', docname: 'Library Desk' }, args: { blueprint: { title: 'Library Desk' } }, context_id: 'desk', expected_revision: 'new', idempotency_key: 'build-1' }, approval_id: 'ap1',
      } },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(blueprintProposal) }]);
    const states = [{ status: 'Failed', done: 3, total: 25, title: 'Library Desk' }, { status: 'Completed', done: 25, total: 25, title: 'Library Desk' }];
    handlers['huf.ai.deskai.app_builder.api.confirm_app_blueprint'] = () => ({ version: 1, status: 'queued', build_id: 'b1', title: 'Library Desk' });
    handlers['huf.ai.deskai.app_builder.build_runs.get_app_build'] = () => ({ version: 1, ...states[0] });
    handlers['huf.ai.deskai.app_builder.build_runs.resume_app_build'] = () => { states.shift(); return { version: 1, status: 'Queued' }; };
    await say('create app');
    await vi.waitFor(() => expect(btn(/Create app/)).toBeTruthy());
    btn(/Create app/).click();
    await vi.waitFor(() => expect(btn(/Resume build/)).toBeTruthy());
    btn(/Resume build/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('Forms, lists, reports and workspace created.'));
    expect(calls.some((call) => call.method === 'resume_app_build')).toBe(true);
  });

  it('lists static quality findings in a Quality section on the blueprint card', async () => {
    vi.spyOn(Date, 'now').mockImplementation(() => 1_000_000);
    const blueprintProposal = {
      version: 1, status: 'proposed', applied: false, kind: 'app_blueprint_create', approval_id: 'ap1',
      artifact: { kind: 'record' },
      review: { title: 'Library Desk', expires_at: 1010, remaining_seconds: 10,
        quality: { findings: [{ where: 'Book form', message: 'No title field.', fix: 'Add a title.' }] } },
      confirm: { method: 'huf.ai.deskai.app_builder.api.confirm_app_blueprint', payload: {
        version: 1, context: { version: 1, context_id: 'desk', site: 'site.test', user: 'u@example.com', route: 'Form/Note/n1', doctype: 'Workspace', docname: 'Library Desk', modified: 'new' },
        action: { version: 1, kind: 'app_blueprint_create', target: { doctype: 'Workspace', docname: 'Library Desk' }, args: { blueprint: { title: 'Library Desk' } }, context_id: 'desk', expected_revision: 'new', idempotency_key: 'build-1' }, approval_id: 'ap1',
      } },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(blueprintProposal) }]);
    await say('create app');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-quality')).toBeTruthy());
    const text = root().querySelector('.huf-deskai-quality')!.textContent ?? '';
    expect(text).toContain('Quality');
    expect(text).toContain('Book form');
    expect(text).toContain('No title field. Fix: Add a title.');
  });

  it('uses each absolute blueprint deadline and refreshes the same card after renewal', async () => {
    let now = 1_000_000;
    vi.spyOn(Date, 'now').mockImplementation(() => now);
    let tick: (() => void) | undefined;
    const blueprintProposal = {
      version: 1, status: 'proposed', applied: false, kind: 'app_blueprint_create', approval_id: 'ap1',
      artifact: { kind: 'record' }, review: { title: 'Library Desk', expires_at: 1010, remaining_seconds: 10 },
      confirm: { method: 'huf.ai.deskai.app_builder.api.confirm_app_blueprint', payload: {
        version: 1, context: { version: 1, context_id: 'desk', site: 'site.test', user: 'u@example.com', route: 'Form/Note/n1', doctype: 'Workspace', docname: 'Library Desk', modified: 'new' },
        action: { version: 1, kind: 'app_blueprint_create', target: { doctype: 'Workspace', docname: 'Library Desk' }, args: { blueprint: { title: 'Library Desk' } }, context_id: 'desk', expected_revision: 'new', idempotency_key: 'build-1' }, approval_id: 'ap1',
      } },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(blueprintProposal) }]);
    vi.spyOn(window, 'setInterval').mockImplementation(((fn: TimerHandler) => {
      tick = fn as () => void;
      return 1;
    }) as typeof window.setInterval);
    vi.spyOn(window, 'clearInterval').mockImplementation(() => {});
    handlers['huf.ai.deskai.app_builder.api.renew_app_blueprint'] = () => ({
      version: 1, approval_id: 'ap1', expires_at: 1100, remaining_seconds: 300,
    });
    handlers['huf.ai.deskai.app_builder.api.confirm_app_blueprint'] = () => ({ version: 1, status: 'created' });
    await say('create app');
    await vi.waitFor(() => expect(btn(/Create app/)).toBeTruthy());
    now += 11_000;
    tick?.();
    await vi.waitFor(() => expect(btn(/Review again/).hidden).toBe(false));
    expect(btn(/Create app/).disabled).toBe(true);
    const card = root().querySelector('.huf-deskai-inline-card');
    btn(/Review again/).click();
    await vi.waitFor(() => expect(btn(/Create app/).disabled).toBe(false));
    expect(root().querySelector('.huf-deskai-inline-card')).toBe(card);
    expect(calls.find((call) => call.method === 'renew_app_blueprint')?.body.payload.reviewed_expires_at).toBe(1010);
    expect(calls.some((call) => call.method === 'confirm_app_blueprint')).toBe(false);
    now = 1_050_000;
    btn(/Create app/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('Forms, lists, reports and workspace created.'));
    expect(calls.find((call) => call.method === 'confirm_app_blueprint')?.body.payload.reviewed_expires_at).toBe(1100);
  });

  it('summarizes blueprint forms, report filters and access while preserving the confirm payload', async () => {
    const payload = { version: 1, approval_id: 'blueprint-1', action: { kind: 'app_blueprint_create', args: { exact: true } } };
    const expiresAt = Math.ceil(Date.now() / 1000) + 600;
    const blueprintProposal = {
      version: 1, status: 'proposed', applied: false, kind: 'app_blueprint_create', approval_id: 'blueprint-1',
      review: { title: 'Library Desk', role: 'Librarian', expires_at: expiresAt, blueprint: {
        title: 'Library Desk', role: 'Librarian',
        doctypes: [{ name: 'Book', fields: [
          { label: 'Book Title', fieldname: 'book_title', fieldtype: 'Data', required: true, in_list_view: true },
          { label: 'Status', fieldname: 'status', fieldtype: 'Select', options: 'Available\\nLoaned' },
        ] }],
        reports: [{ name: 'Available Books', doctype: 'Book', columns: ['book_title'], filters: [['status', '=', 'Available'], ['book_title', 'like', 'Guide']] }],
      } },
      confirm: { method: 'huf.ai.deskai.app_builder.api.confirm_app_blueprint', payload },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(blueprintProposal) }]);
    handlers[blueprintProposal.confirm.method] = () => ({ version: 1, status: 'created' });
    await say('create app');
    await vi.waitFor(() => expect(btn(/Create app/)).toBeTruthy());
    const card = root().querySelector('.huf-deskai-inline-card')!;
    expect(card.textContent).toContain('Forms');
    expect(card.textContent).toContain('Book form');
    expect(card.textContent).toContain('Reports');
    expect(card.textContent).toContain('Status is Available');
    expect(card.textContent).toContain('Book Title contains Guide');
    expect(card.textContent).toContain('Access');
    expect(card.textContent).toContain('Librarian');
    expect(card.textContent).not.toContain('["status","="');
    expect((card.querySelector('details') as HTMLDetailsElement).open).toBe(false);
    (card.querySelector('details summary') as HTMLElement).click();
    expect(card.textContent).toContain('Field name: book_title');
    expect(card.textContent).toContain('operator = · value Available');
    btn(/Create app/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('Forms, lists, reports and workspace created.'));
    expect(calls.find((call) => call.method === 'confirm_app_blueprint')?.body).toEqual({
      payload: { ...payload, reviewed_expires_at: expiresAt },
    });
  });

  it('sends the reviewed deadline when confirming a Studio app draft', async () => {
    const payload = { version: 1, approval_id: 'studio-1', action: { kind: 'studio_app_draft_create', args: { blueprint: { slug: 'library', title: 'Library', pages: [] } } } };
    const expiresAt = Math.ceil(Date.now() / 1000) + 600;
    const studioProposal = {
      version: 1, status: 'proposed', applied: false, kind: 'studio_app_draft_create', approval_id: 'studio-1',
      review: { expires_at: expiresAt, blueprint: { slug: 'library', title: 'Library', pages: [] } },
      confirm: { method: 'huf.ai.deskai.studio_authoring.api.confirm_studio_app_draft', payload },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(studioProposal) }]);
    handlers[studioProposal.confirm.method] = () => ({ version: 1, status: 'draft_created', preview_url: '/dev/library' });
    await say('create studio app');
    await vi.waitFor(() => expect(btn(/Create draft/)).toBeTruthy());
    btn(/Create draft/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('Studio draft saved'));
    expect(calls.find((call) => call.method === 'confirm_studio_app_draft')?.body).toEqual({
      payload: { ...payload, reviewed_expires_at: expiresAt },
    });
  });

  describe('Builder pages', () => {
    const exposure = { doctype: 'Book', fields: ['title', 'email'], personal_fields: ['email'], text: 'Anyone can see Title, Email of Book: records where published = 1 (3 now).' };
    const builder = (kind: string, review: any, method: string) => {
      const payload = { version: 1, approval_id: 'b1', action: { kind } };
      setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify({ version: 1, status: 'proposed', applied: false, kind, approval_id: 'b1', review, confirm: { method, payload } }) }]);
      return payload;
    };
    const card = () => root().querySelector('.huf-deskai-inline-card') as HTMLElement;
    const API = 'huf.ai.deskai.builder_authoring';

    it('creates a page draft and links to the editor', async () => {
      const method = `${API}.api.confirm_builder_page`;
      const payload = builder('builder_page_draft_create', { title: 'Catalogue', route: 'books', archetype: 'listing', exposure, quality: { findings: [{ check: 'x', where: 'source', message: 'No detail page.', fix: '' }] } }, method);
      handlers[method] = () => ({ version: 1, status: 'draft_created', published: false, page: 'page-1a2b', title: 'Catalogue', route: 'books', editor_url: '/builder/page/page-1a2b' });
      await say('create a catalogue page');
      await vi.waitFor(() => expect(card()).toBeTruthy());
      expect(card().querySelector('h3')?.textContent).toBe('Create website page draft');
      expect(card().textContent).toContain('Anyone can see Title, Email of Book');
      expect(card().textContent).toContain('Nobody until it is published');
      expect(card().textContent).not.toMatch(/undefined|Fix:/);
      btn(/Create page draft/).click();
      await vi.waitFor(() => expect(card().textContent).toContain('Page draft saved in Builder'));
      expect(calls.find((c) => c.method === 'confirm_builder_page')?.body).toEqual({ payload });
      expect(card().querySelector('a[href="/builder/page/page-1a2b"]')).toBeTruthy();
    });

    it('shows each draft edit and says a live page is not touched', async () => {
      const method = `${API}.api.confirm_builder_patch`;
      builder('builder_draft_patch', { page: 'page-1a2b', title: 'Catalogue', live: true, exposure, data_waits_for_publish: true, diff: [
        { op: 'ops[0]', block: 'h1a2', what: 'text', before: 'Old', after: 'New' },
        { op: 'ops[1]', block: 'h1a3', what: 'desktop style', before: { color: null }, after: { color: '#112233' } },
      ] }, method);
      handlers[method] = () => ({ version: 1, status: 'draft_updated', draft_only: true, changes: 2, page: 'page-1a2b', title: 'Catalogue', editor_url: '/builder/page/page-1a2b' });
      await say('change the heading');
      await vi.waitFor(() => expect(card()).toBeTruthy());
      expect(card().querySelector('h3')?.textContent).toBe('Edit website page draft');
      expect(card().textContent).toContain('Old → New');
      expect(card().textContent).toContain('#112233');
      expect(card().textContent).not.toContain('[object Object]');
      expect(card().textContent).toContain('The live page stays as it is');
      expect(card().textContent).toContain('Anyone can see Title, Email of Book');
      expect(card().textContent).toContain('After the next publish');
      btn(/Apply draft edits/).click();
      await vi.waitFor(() => expect(card().textContent).toContain('Page draft updated (2 changes)'));
    });

    it('states visibility, exposed records and home page before publishing', async () => {
      const method = `${API}.publish_api.confirm_builder_publish`;
      builder('builder_publish_page', { page: 'page-1a2b', title: 'Catalogue', route: 'books', guest_visible: true, becomes_home: true, exposure: { ...exposure, also: [{ doctype: 'Event', fields: ['subject'], filter: { status: ['in', ['Open', 'Full']] }, all_public: false }] } }, method);
      handlers[method] = () => ({ version: 1, status: 'published_verified', page: 'page-1a2b', title: 'Catalogue', route: 'books', editor_url: '/builder/page/page-1a2b' });
      await say('publish it');
      await vi.waitFor(() => expect(card()).toBeTruthy());
      expect(card().querySelector('h3')?.textContent).toBe('Publish website page');
      for (const text of ['Anyone on the internet, without signing in', 'Anyone can see Title, Email of Book', 'May be personal data', 'becomes the home page', 'subject of Event: records where status in Open, Full']) {
        expect(card().textContent).toContain(text);
      }
      btn(/Publish page/).click();
      await vi.waitFor(() => expect(card().textContent).toContain('Published at /books'));
      expect(card().querySelector('a[href="/books"]')).toBeTruthy();
    });

    it('reports a publish whose check failed as live but not verified', async () => {
      const method = `${API}.publish_api.confirm_builder_publish`;
      builder('builder_publish_page', { page: 'page-1a2b', title: 'Members', route: 'members', guest_visible: false, exposure: null }, method);
      handlers[method] = () => ({ version: 1, status: 'published_unverified', verification_error: 'The page did not render without errors.', page: 'page-1a2b', route: 'members', editor_url: '/builder/page/page-1a2b' });
      await say('publish it');
      await vi.waitFor(() => expect(card()).toBeTruthy());
      expect(card().textContent).toContain('Signed-in users only');
      expect(card().textContent).toContain('This page shows only its own text');
      btn(/Publish page/).click();
      await vi.waitFor(() => expect(card().textContent).toContain('Published, but NOT verified'));
      expect(card().textContent).toContain('did not render');
    });
  });

  it('renders the proposal inline and Apply posts the exact confirm payload once', async () => {
    setup(() => [{ name: 't1', tool: 'deskai_propose_studio_text', tool_result: JSON.stringify(proposal) }]);
    handlers[proposal.confirm.method] = () => ({ version: 1, draft_only: true });
    await say('change heading');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-inline-card')).toBeTruthy());
    expect(root().textContent).toContain('New');
    expect(calls.some((c) => c.method === 'confirm_studio_draft')).toBe(false);
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('Draft saved'));
    const confirms = calls.filter((c) => c.method === 'confirm_studio_draft');
    expect(confirms).toHaveLength(1);
    expect(confirms[0].body).toEqual({ payload: confirmPayload });
    expect(calls.some((c) => c.method.startsWith('propose_'))).toBe(false);
  });

  it('keeps the review and offers Review again when the confirm is stale', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: proposal }]);
    handlers[proposal.confirm.method] = () => ({
      ok: false, data: { exc_type: 'TimestampMismatchError', exc: 'x' },
    });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(btn(/Review again/).hidden).toBe(false));
    expect(root().textContent).toContain('Old');
    expect(root().textContent).toContain('New');
    expect(root().textContent).toContain('changed on the server');
    expect(root().textContent).toContain('refresh the form before reviewing again');
  });

  it('refuses Apply when the reviewed form has unsaved edits', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    const form = (window as any).cur_frm;
    form.is_dirty = () => true;
    handlers[proposal.confirm.method] = () => ({ version: 1, draft_only: true });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    expect(root().textContent).toContain('Save or discard your form edits');
    expect(calls.some((c) => c.method === 'confirm_studio_draft')).toBe(false);
    expect(form.reload_doc).not.toHaveBeenCalled();
  });

  it('does not refresh a newly navigated form when Apply finishes', async () => {
    let resolve: (value: any) => void = () => {};
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    const reviewedForm = (window as any).cur_frm;
    const otherReload = vi.fn();
    handlers[proposal.confirm.method] = () => new Promise((done) => { resolve = done; });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(calls.some((c) => c.method === 'confirm_studio_draft')).toBe(true));
    (window as any).frappe.get_route = () => ['Form', 'Customer', 'c1'];
    (window as any).cur_frm = { doctype: 'Customer', doc: { name: 'c1', modified: MOD }, is_dirty: () => false, reload_doc: otherReload };
    resolve({ version: 1, draft_only: true });
    await vi.waitFor(() => expect(root().textContent).toContain('Draft saved'));
    expect(reviewedForm.reload_doc).not.toHaveBeenCalled();
    expect(otherReload).not.toHaveBeenCalled();
  });

  it('preserves edits typed while Apply is pending', async () => {
    let resolve: (value: any) => void = () => {};
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    const form = (window as any).cur_frm;
    const reload = form.reload_doc;
    handlers[proposal.confirm.method] = () => new Promise((done) => { resolve = done; });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(calls.some((c) => c.method === 'confirm_studio_draft')).toBe(true));
    form.is_dirty = () => true;
    resolve({ version: 1, draft_only: true });
    await vi.waitFor(() => expect(root().textContent).toContain('Draft saved'));
    expect(reload).not.toHaveBeenCalled();
    expect(form.is_dirty()).toBe(true);
  });

  it('does not send Review again after navigation away from the reviewed form', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    handlers[proposal.confirm.method] = () => ({ ok: false, data: { exc_type: 'ValidationError', exc: 'x' } });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(btn(/Review again/).hidden).toBe(false));
    (window as any).frappe.get_route = () => ['Form', 'Customer', 'c1'];
    const before = calls.filter((c) => c.method === 'run_agent_sync_chat').length;
    btn(/Review again/).click();
    expect(root().textContent).toContain('Return to the reviewed record');
    expect(calls.filter((c) => c.method === 'run_agent_sync_chat')).toHaveLength(before);
  });

  it('creates and stamps the conversation before the first run, and re-stamps every later turn', async () => {
    setup(() => []);
    await say('hello');
    await vi.waitFor(() => expect(root().textContent).toContain('Done'));
    await vi.waitFor(() => expect((root().querySelector('.huf-deskai-send') as HTMLButtonElement).disabled).toBe(false));
    await say('again');
    await vi.waitFor(() => expect(calls.filter((c) => c.method === 'run_agent_sync_chat')).toHaveLength(2));
    const order = calls.map((c) => c.method).filter((m) => ['insert', 'set_conversation_context', 'run_agent_sync_chat'].includes(m));
    expect(order).toEqual(['insert', 'set_conversation_context', 'run_agent_sync_chat', 'set_conversation_context', 'run_agent_sync_chat']);
    expect(calls.find((c) => c.method === 'insert')!.body.doc).toMatchObject({ channel: 'deskai', session_id: 'deskai:u@example.com' });
    const second = calls.filter((c) => c.method === 'run_agent_sync_chat')[1].body;
    expect(second).toMatchObject({ conversation_id: 'c1' });
    expect(second.create_new).toBeUndefined();
    expect(calls.filter((c) => c.method === 'set_conversation_context')[1].body.context).toMatchObject({ doctype: 'Note', docname: 'n1', modified: MOD });
  });

  it('applies navigate: sort setting first, then route, with chip and undo', async () => {
    const nav = {
      version: 1, status: 'navigate', applied: false,
      artifact: { kind: 'navigate', fields: { view: 'list', doctype: 'Note', route: '/app/note?status=Open',
        route_options: { status: 'Open' }, sort: { field: 'amount', order: 'desc' } } },
    };
    setup(() => [{ name: 't1', tool: 'deskai_navigate', tool_result: JSON.stringify(nav) }]);
    await say('open notes');
    await vi.waitFor(() => expect(root().textContent).toContain('Opened Note list filtered by status = Open, sorted by amount desc'));
    expect(saved[0]).toEqual(['Note', 'List', { sort_by: 'amount', sort_order: 'desc' }]);
    expect(routes[0]).toEqual(['List', 'Note', 'List']);
    expect((window as any).frappe.route_options).toEqual({ status: 'Open' });
    btn(/Undo/).click();
    expect(saved[1]).toEqual(['Note', 'List', { filters: [], sort_by: 'modified', sort_order: 'desc' }]);
    expect(routes[1]).toEqual(['Form', 'Note', 'n1']);
    expect(root().textContent).toContain('Reverted');
  });

  it('restores the prior saved filters and sort on Undo, and clears filters that were unset', async () => {
    const nav = {
      version: 1, status: 'navigate', applied: false,
      summary: 'Note list filtered by status = Open, sorted by amount desc',
      artifact: { kind: 'navigate', fields: { view: 'list', doctype: 'Note', route: '/app/note?status=Open',
        route_options: { status: 'Open' }, sort: { field: 'amount', order: 'desc' } } },
    };
    setup(() => [{ name: 't1', tool: 'deskai_navigate', tool_result: JSON.stringify(nav) }]);
    const prior = [['status', '=', 'Draft']];
    (window as any).frappe.model.user_settings.Note.List.filters = prior;
    await say('open notes');
    await vi.waitFor(() => expect(root().textContent).toContain('Opened Note list filtered by status = Open, sorted by amount desc'));
    btn(/Undo/).click();
    expect(saved.at(-1)).toEqual(['Note', 'List', { filters: prior, sort_by: 'modified', sort_order: 'desc' }]);
  });

  it('snapshots and restores filters even when no sort is requested', async () => {
    const nav = {
      version: 1, status: 'navigate', applied: false,
      artifact: { kind: 'navigate', fields: { view: 'list', doctype: 'Note', route: '/app/note?status=Open',
        route_options: { status: 'Open' }, sort: null } },
    };
    setup(() => [{ name: 't1', tool: 'deskai_navigate', tool_result: JSON.stringify(nav) }]);
    await say('open notes');
    await vi.waitFor(() => expect(root().textContent).toContain('Opened Note list filtered by status = Open'));
    expect(saved).toEqual([]);
    btn(/Undo/).click();
    expect(saved).toEqual([['Note', 'List', { filters: [], sort_by: 'modified', sort_order: 'desc' }]]);
    expect(btn(/Undo/).getAttribute('aria-label')).toBe('Undo this navigation');
  });

  it('never shows a Python module path from a framework error', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    handlers[proposal.confirm.method] = () => ({
      ok: false,
      data: {
        exc_type: 'ValidationError',
        _server_messages: JSON.stringify([JSON.stringify({
          message: "Failed to get method for command huf.ai.deskai.webpage_action_api.confirm_web_page_create with No module named 'huf.ai.deskai.web_page_api'",
        })]),
      },
    });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(btn(/Review again/).hidden).toBe(false));
    expect(root().textContent).not.toMatch(/huf\.ai|No module named|Failed to get method/);
    expect(root().textContent).toContain('could not be applied');
    expect(root().querySelector('.huf-deskai-draft-actions')!.hasAttribute('hidden')).toBe(false);
  });

  it('collapses the empty action row after Apply succeeds', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    handlers[proposal.confirm.method] = () => ({ version: 1, draft_only: true });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('Draft saved'));
    expect((root().querySelector('.huf-deskai-draft-actions') as HTMLElement).hidden).toBe(true);
  });

  it('shows read tools as a collapsed chip', async () => {
    setup(() => [{ name: 't1', tool: 'deskai_get_context', tool_result: JSON.stringify({ status: 'ok', record: { docname: 'n1', title: 'T' } }) }]);
    await say('what is this');
    await vi.waitFor(() => expect(root().querySelector('details.huf-deskai-read')).toBeTruthy());
    expect(root().querySelector('summary')!.textContent).toContain('Read the open record: n1');
  });

  it('summarizes legacy and current record formats without exposing HTML or secret fields', async () => {
    setup(() => [{ name: 't1', tool: 'deskai_get_context', tool_result: JSON.stringify({
      status: 'ok', record: { name: 'n1', title: '<b>Quarterly note</b>', fields: {
        summary: 'Reviewed by the team', api_secret: 'never-show-this',
        notes: '<script>stealCredentials()</script><img src=x onerror=alert(1)>safe note',
        detail: 'Authorization: Bearer private-token',
      } },
    }) }]);
    await say('what is this');
    await vi.waitFor(() => expect(root().querySelector('details.huf-deskai-read')).toBeTruthy());
    const chip = root().querySelector('details.huf-deskai-read')!;
    expect(chip.textContent).toContain('Quarterly note');
    expect(chip.textContent).toContain('Reviewed by the team');
    expect(chip.textContent).toContain('safe note');
    expect(chip.textContent).not.toContain('never-show-this');
    expect(chip.textContent).not.toContain('stealCredentials');
    expect(chip.textContent).not.toContain('onerror');
    expect(chip.textContent).not.toContain('private-token');
    expect(chip.querySelector('script, img')).toBeNull();

    setup(() => [{ name: 't1', tool: 'deskai_get_context', tool_result: JSON.stringify({
      record: { name: 'legacy-1', title: 'Legacy record', status: 'Open', password: 'hidden-value' },
    }) }]);
    await say('read legacy record');
    await vi.waitFor(() => expect(root().querySelector('details.huf-deskai-read')).toBeTruthy());
    expect(root().textContent).toContain('Status');
    expect(root().textContent).toContain('Open');
    expect(root().textContent).not.toContain('hidden-value');
  });

  it('shows an announced Working status with a spinner while the answer is pending', async () => {
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => { release = resolve; });
    setup(() => []);
    handlers['huf.ai.chat_api.run_agent_sync_chat'] = () => { void gate; return { conversation_id: 'c1', agent_run_id: 'r1' }; };
    handlers['frappe.client.get_list'] = (b) => (b.doctype === 'Agent Tool Call' ? [] : [{ name: 'r1', status: 'Running' }]);
    await say('hello');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-working')).toBeTruthy());
    const working = root().querySelector('.huf-deskai-working') as HTMLElement;
    expect(working.querySelector('[role="status"]')).toBeTruthy();
    expect(working.textContent).toContain('Understanding your request…');
    expect(working.querySelector('.huf-deskai-spinner')!.getAttribute('aria-hidden')).toBe('true');
    expect(working.querySelector('.huf-deskai-elapsed')!.textContent).toBe('0s');
    release();
  });

  it('continues the same run after a soft timeout and reads tool calls again after terminal status', async () => {
    vi.useFakeTimers();
    let status = 'Running';
    let terminalToolReads = 0;
    const lateTool = { name: 'late-tool', tool: 'x', tool_result: JSON.stringify(proposal) };
    setup(() => []);
    handlers['frappe.client.get_list'] = (b) => (b.doctype === 'Agent Tool Call'
      ? (status === 'Success' && ++terminalToolReads > 1 ? [lateTool] : [])
      : [{ name: 'r1', status, response: 'Done' }]);
    await say('make a draft');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-working')).toBeTruthy());
    await vi.advanceTimersByTimeAsync(120_100);
    await vi.waitFor(() => expect(root().textContent).toContain('Continue waiting'));
    expect(calls.filter((c) => c.method === 'run_agent_sync_chat')).toHaveLength(1);
    expect(calls.some((c) => c.method === 'confirm_studio_draft')).toBe(false);

    status = 'Success';
    btn(/Continue waiting/).click();
    await vi.waitFor(() => expect(root().querySelectorAll('.huf-deskai-inline-card')).toHaveLength(1));
    expect(calls.filter((c) => c.method === 'run_agent_sync_chat')).toHaveLength(1);
    expect(calls.filter((c) => c.method === 'get_list').slice(-3).map((c) => c.body.doctype))
      .toEqual(['Agent Tool Call', 'Agent Run', 'Agent Tool Call']);
    expect(calls.some((c) => c.method === 'confirm_studio_draft')).toBe(false);
  });

  it('ignores poll responses after the Desk route changes', async () => {
    let releaseRunRead: (value: any) => void = () => {};
    setup(() => []);
    handlers['frappe.client.get_list'] = (b) => (b.doctype === 'Agent Tool Call' || (b.doctype === 'Agent Run' && !b.filters.status)
      ? [] // the pre-send listing of the conversation's earlier runs
      : new Promise((resolve) => { releaseRunRead = resolve; }));
    await say('hello');
    await vi.waitFor(() => expect(calls.some((c) => c.method === 'get_list')).toBe(true));
    (window as any).frappe.get_route = () => ['Form', 'Customer', 'c1'];
    releaseRunRead([{ name: 'r1', status: 'Success', response: 'Stale response' }]);
    await Promise.resolve();
    await Promise.resolve();
    expect(root().textContent).not.toContain('Stale response');
    expect(root().querySelector('.huf-deskai-inline-card')).toBeNull();
    expect(calls.filter((c) => c.method === 'run_agent_sync_chat')).toHaveLength(1);
  });

  it('renders review field keys in title case', async () => {
    const page = {
      version: 1, status: 'proposed', applied: false, kind: 'web_page_create', approval_id: 'ap2',
      review: { title: 'Hello', route: 'hello', published: false, values: { heading: 'Hi', hero_title: 'Big' } },
      confirm: { method: 'huf.ai.deskai.webpage_action_api.confirm_web_page_create', payload: { approval_id: 'ap2' } },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(page) }]);
    await say('make a page');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-inline-card')).toBeTruthy());
    const labels = [...root().querySelectorAll('.huf-deskai-inline-card dt')].map((n) => n.textContent);
    expect(labels).toContain('Heading');
    expect(labels).toContain('Hero Title');
    expect(labels).not.toContain('heading');
    expect(btn(/Create unpublished/).classList.contains('huf-deskai-apply')).toBe(true);
  });

  it('shows Applied as a success note, keeps the rows, and never the orange caution bar', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    handlers[proposal.confirm.method] = () => ({ version: 1, draft_only: true });
    await say('change heading');
    await vi.waitFor(() => expect(btn(/Apply text change/)).toBeTruthy());
    btn(/Apply text change/).click();
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-note--success')).toBeTruthy());
    const note = root().querySelector('.huf-deskai-note--success') as HTMLElement;
    expect(note.getAttribute('role')).toBe('status');
    expect(note.querySelector('strong')!.textContent).toBe('Applied');
    expect(note.textContent).toContain('Draft saved. Nothing is published yet.');
    expect(note.querySelector('svg.huf-deskai-icon-check-circle')!.getAttribute('width')).toBe('16');
    expect(note.classList.contains('huf-deskai-status')).toBe(false);
    const card = root().querySelector('.huf-deskai-inline-card') as HTMLElement;
    expect(card.classList.contains('is-applied')).toBe(true);
    expect(card.textContent).toContain('Old');
  });

  it('cuts the reply to one line when a proposal card is present', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    await say('change heading');
    await vi.waitFor(() => expect(root().textContent).toContain('Proposal ready: review and apply below.'));
    expect(root().textContent).not.toContain('Done');
  });

  it('keeps the Studio next-step note beside the proposal line', async () => {
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }]);
    const note = 'You asked for a web app in Studio. The Studio app is the next step: apply this data model first.';
    const base = handlers['frappe.client.get_list'];
    handlers['frappe.client.get_list'] = (b) => (b.doctype === 'Agent Tool Call'
      ? base(b)
      : [{ name: 'r1', status: 'Success', response: `Proposed a blueprint. ${note}` }]);
    await say('build a web app');
    await vi.waitFor(() => expect(root().textContent).toContain('Proposal ready: review and apply below. ' + note));
  });

  it('marks earlier cards stale while a new turn runs and restores them after', async () => {
    let rows: any[] = [{ name: 't1', tool: 'x', tool_result: JSON.stringify(proposal) }];
    setup(() => rows);
    await say('change heading');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-inline-card')).toBeTruthy());
    await vi.waitFor(() => expect((root().querySelector('.huf-deskai-send') as HTMLButtonElement).disabled).toBe(false));
    rows = [];
    handlers['frappe.client.get_list'] = (b) => (b.doctype === 'Agent Tool Call' ? [] : [{ name: 'r1', status: 'Running' }]);
    await say('again');
    const card = () => root().querySelector('.huf-deskai-inline-card') as HTMLElement;
    await vi.waitFor(() => expect(card().classList.contains('is-stale')).toBe(true));
    expect(card().getAttribute('aria-hidden')).toBe('true');
    const log = root().querySelector('.huf-deskai-chat-log')!;
    expect(log.lastElementChild!.classList.contains('huf-deskai-working')).toBe(true);
    expect(log.lastElementChild!.previousElementSibling!.textContent).toContain('again');
  });

  it('offers an intro line and prompt chips that fill the composer without sending', async () => {
    setup(() => []);
    await vi.waitFor(() => expect(root()).toBeTruthy());
    expect(root().querySelector('.huf-deskai-empty')!.textContent)
      .toContain('Ask about this Note or draft a change. Nothing saves until you Apply.');
    const chips = [...root().querySelectorAll('.huf-deskai-prompt')] as HTMLButtonElement[];
    expect(chips.length).toBeGreaterThanOrEqual(2);
    expect(chips.length).toBeLessThanOrEqual(3);
    chips[0].click();
    expect((root().querySelector('textarea') as HTMLTextAreaElement).value).toBe(chips[0].textContent);
    expect(calls.some((c) => c.method === 'run_agent_sync_chat')).toBe(false);
  });
});

describe('DeskAI failed run message', () => {
  async function failedRun(errorMessage: string) {
    setup(() => []);
    const base = handlers['frappe.client.get_list'];
    handlers['frappe.client.get_list'] = (b) => (b.doctype === 'Agent Run'
      ? [{ name: 'r1', status: 'Failed', response: '', error_message: errorMessage }]
      : base(b));
    await say('hello');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-publish-error')).toBeTruthy());
    return root().querySelector('.huf-deskai-publish-error')!.textContent;
  }

  it('shows the run user-safe error message', async () => {
    expect(await failedRun('Google took too long to respond: run again in a moment.')).toBe('Google took too long to respond: run again in a moment.');
  });

  it('falls back to the generic text for tracebacks', async () => {
    expect(await failedRun('Traceback (most recent call last):\n  File "x.py", line 1')).toBe('The assistant could not finish this request.');
  });

  it('renders the studio_draft_patch approval card and posts its confirm payload', async () => {
    const patch = {
      version: 1, status: 'proposed', applied: false, kind: 'studio_draft_patch', approval_id: 'ap1',
      artifact: { kind: 'draft_diff' }, review: { diff: [{ path: 'hero.title', before: 'A', after: 'B' }] },
      confirm: { method: 'huf.ai.deskai.restore.studio_patch_api.confirm_studio_patch', payload: { version: 1, approval_id: 'ap1', action: { kind: 'studio_draft_patch', args: { ops: [{}] } } } },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(patch) }]);
    handlers['huf.ai.deskai.restore.studio_patch_api.confirm_studio_patch'] = () => ({ version: 1, draft_only: true, changes: 1 });
    await say('edit the hero');
    await vi.waitFor(() => expect(btn(/Apply draft edits/)).toBeTruthy());
    expect(root().textContent).toContain('Edit Studio draft');
    expect(root().textContent).toContain('hero.title');
    btn(/Apply draft edits/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('Draft updated (1 change)'));
  });

  it('shows an auto-applied action as a notice that names the mode and links to the page, with no Apply card or Undo', async () => {
    const applied = {
      version: 1, status: 'auto_applied', applied: true, auto_approved: true, kind: 'studio_draft_patch', approval_id: 'ap1', approval_mode: 'auto',
      outcome: { version: 1, draft_only: true, changes: 2, app_name: 'app1', page_name: 'pg1' }, undo: null,
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(applied) }]);
    await say('edit the hero');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-auto-applied')).toBeTruthy());
    const notice = root().querySelector('.huf-deskai-auto-applied') as HTMLElement;
    expect(notice.textContent).toContain('Applied by your approval mode (Auto-apply drafts): Studio draft edited.');
    expect(notice.getAttribute('role')).toBeNull();
    expect((notice.querySelector('a') as HTMLAnchorElement).getAttribute('href')).toBe('/studio/app/app1/pg1');
    expect(btn(/Apply draft edits/)).toBeFalsy();
    expect(btn(/Undo/)).toBeFalsy();
  });

  describe('undo for an auto-applied draft edit', () => {
    const DRAFT_UNDO = 'huf.ai.deskai.restore.draft_undo.confirm_draft_undo';
    const applied = {
      version: 1, status: 'auto_applied', applied: true, auto_approved: true, kind: 'studio_draft_patch', approval_id: 'ap1', approval_mode: 'auto',
      outcome: { version: 1, draft_only: true, changes: 2, app_name: 'app1', page_name: 'pg1' },
      undo: { kind: 'studio_draft_undo', source_approval_id: 'ap1' },
    };
    const serverError = (message: string) => ({ ok: false, data: { exc_type: 'ValidationError', _server_messages: JSON.stringify([JSON.stringify({ message })]) } });
    const notice = () => root().querySelector('.huf-deskai-auto-applied') as HTMLElement;

    it('offers Undo, restores at once with no approval card, and cannot be used twice', async () => {
      setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(applied) }]);
      handlers[DRAFT_UNDO] = () => ({ version: 1, status: 'draft_restored', app_name: 'app1', page_name: 'pg1' });
      await say('edit the hero');
      await vi.waitFor(() => expect(btn(/Undo/)).toBeTruthy());
      btn(/Undo/).click();
      await vi.waitFor(() => expect(notice().textContent).toContain('Undone: the draft is back to how it was before this edit.'));
      expect(calls.filter((c) => c.method === 'confirm_draft_undo')).toHaveLength(1);
      expect(calls.find((c) => c.method === 'confirm_draft_undo')!.body).toEqual({ approval_id: 'ap1' });
      expect(calls.some((c) => /propose|confirm_studio_patch/.test(c.method))).toBe(false);
      expect(btn(/Undo/).hidden).toBe(true);
      expect(btn(/Confirm|Apply/)).toBeFalsy();
    });

    it('shows the server message and removes Undo when the draft changed since', async () => {
      setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(applied) }]);
      handlers[DRAFT_UNDO] = () => serverError('The draft changed since; undo is no longer safe');
      await say('edit the hero');
      await vi.waitFor(() => expect(btn(/Undo/)).toBeTruthy());
      btn(/Undo/).click();
      await vi.waitFor(() => expect(notice().textContent).toContain('The draft changed since; undo is no longer safe'));
      expect(btn(/Undo/).hidden).toBe(true);
    });

    it('keeps Undo available after a failure that is not final', async () => {
      setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(applied) }]);
      handlers[DRAFT_UNDO] = () => ({ ok: false, data: { exc_type: 'ServerError' } });
      await say('edit the hero');
      await vi.waitFor(() => expect(btn(/Undo/)).toBeTruthy());
      btn(/Undo/).click();
      await vi.waitFor(() => expect(notice().textContent).toContain('The edit could not be undone.'));
      expect(btn(/Undo/).hidden).toBe(false);
    });
  });

  it('shows "+N more" past 12 patch rows and a plain, non-sticky note when auto approval falls back', async () => {
    const diff = Array.from({ length: 15 }, (_, i) => ({ path: `b${i}`, before: 'a', after: 'b' }));
    const patch = {
      version: 1, status: 'proposed', applied: false, kind: 'studio_draft_patch', approval_id: 'ap1',
      artifact: { kind: 'draft_diff' }, review: { diff }, auto_approval: { applied: false, reason: 'The page changed since the review.' },
      confirm: { method: 'huf.ai.deskai.restore.studio_patch_api.confirm_studio_patch', payload: { version: 1, approval_id: 'ap1', action: { kind: 'studio_draft_patch', args: { ops: [{}] } } } },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(patch) }]);
    await say('edit');
    await vi.waitFor(() => expect(btn(/Apply draft edits/)).toBeTruthy());
    expect(root().textContent).toContain('+3 more');
    const note = root().querySelector('.huf-deskai-info-note') as HTMLElement;
    expect(note.textContent).toBe('Needs your approval: The page changed since the review.');
    expect(root().querySelector('.huf-deskai-review-note.huf-deskai-info-note')).toBeNull();
  });

  describe('approval mode chip', () => {
    const chip = () => root().querySelector('.huf-deskai-mode-chip') as HTMLButtonElement;
    const pick = (mode: string) => (root().querySelector(`.huf-deskai-mode-item[data-mode="${mode}"]`) as HTMLButtonElement).click();

    it('lists every mode with a description and disables the ones above the ceiling', async () => {
      setup(() => [], ['Form', 'Note', 'n1'], { max_approval_mode: 'auto' });
      await vi.waitFor(() => expect(chip()).toBeTruthy());
      expect(chip().getAttribute('aria-label')).toContain('Approval mode: Ask every time');
      const full = root().querySelector('.huf-deskai-mode-item[data-mode="full"]') as HTMLButtonElement;
      expect(full.disabled).toBe(true);
      expect(full.textContent).toContain('Turned off by your admin');
      expect((root().querySelector('.huf-deskai-mode-item[data-mode="auto"]') as HTMLButtonElement).disabled).toBe(false);
      expect(root().querySelector('.huf-deskai-mode-item[data-mode="auto"]')!.textContent).toContain('Reversible changes');
    });

    it('is static text when only Ask is allowed', async () => {
      setup(() => []);
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-mode-chip')).toBeTruthy());
      expect(chip().tagName).toBe('SPAN');
    });

    it('shows the server effective mode after saving, and the lower one when the server clamps', async () => {
      setup(() => [], ['Form', 'Note', 'n1'], { max_approval_mode: 'full' });
      handlers['huf.ai.deskai.modes.approval_modes.set_conversation_mode'] = () => ({ mode: 'auto', ceiling: 'auto', modes: ['ask', 'auto'] });
      await say('hi');
      await vi.waitFor(() => expect(calls.some((c) => c.method === 'run_agent_sync_chat')).toBe(true));
      pick('full');
      await vi.waitFor(() => expect(chip().getAttribute('aria-label')).toMatch(/Approval mode: Auto-apply drafts\./));
      expect(root().querySelector('.huf-deskai-mode-note')!.textContent).toMatch(/Your admin limits this to Auto-apply drafts(?! and)/);
      expect((root().querySelector('.huf-deskai-mode-item[data-mode="full"]') as HTMLButtonElement).disabled).toBe(true);
    });

    it('reverts to the held mode with a visible message when saving fails', async () => {
      setup(() => [], ['Form', 'Note', 'n1'], { max_approval_mode: 'auto' });
      handlers['huf.ai.deskai.modes.approval_modes.set_conversation_mode'] = () => ({ ok: false, data: { exc_type: 'PermissionError' } });
      await say('hi');
      await vi.waitFor(() => expect(calls.some((c) => c.method === 'run_agent_sync_chat')).toBe(true));
      pick('auto');
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-mode-note')!.textContent).toContain("Couldn't change approval mode. Still on Ask every time."));
      expect(chip().getAttribute('aria-label')).toContain('Approval mode: Ask every time');
      expect(chip().getAttribute('aria-invalid')).toBe('true');
    });
  });

  it('undo shows a preparing state, offers Cancel, and links when the Studio page is not open', async () => {
    const applied = {
      version: 1, status: 'auto_applied', applied: true, kind: 'studio_publish_page', approval_id: 'ap1', approval_mode: 'full',
      outcome: { version: 1, status: 'published_verified', served: { route: '/x' }, page_name: 'pg1', app_name: 'app1' },
      undo: { kind: 'studio_restore_page', source_approval_id: 'ap1' },
    };
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(applied) }], ['Form', 'Note', 'n1'], { max_approval_mode: 'full' });
    await say('publish');
    await vi.waitFor(() => expect(btn(/Undo/)).toBeTruthy());
    btn(/Undo/).click();
    await vi.waitFor(() => expect(root().textContent).toContain('To undo this publish, open the Studio page it belongs to.'));
    expect(root().textContent).not.toContain('to to');
    expect(btn(/Undo/).hidden).toBe(false);
    expect(root().querySelector('.huf-deskai-restore-action')).toBeTruthy();
  });
});

describe('DeskAI review follow-ups', () => {
  const blueprint = (pages: unknown[]) => ({
    version: 1, status: 'proposed', applied: false, kind: 'studio_app_draft_create', approval_id: 'studio-9',
    review: { expires_at: Math.ceil(Date.now() / 1000) + 600, blueprint: { slug: 'sm', title: 'Student management', pages } },
    confirm: { method: 'huf.ai.deskai.studio_authoring.api.confirm_studio_app_draft', payload: { version: 1, approval_id: 'studio-9', action: { kind: 'studio_app_draft_create' } } },
  });

  it('drops the empty route and empty items rows from a Studio proposal', async () => {
    const card = blueprint([{ title: 'Student management', route: '/', intro: 'Home', sections: [{ heading: 'Items', body: '' }, { heading: 'Welcome', body: 'Hi' }] }]);
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(card) }]);
    await say('make an app');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-inline-card')).toBeTruthy());
    const labels = [...root().querySelectorAll('.huf-deskai-inline-card dt')].map((n) => n.textContent);
    expect(labels).toContain('Student management');
    expect(labels).not.toContain('Student management · /');
    expect(labels).not.toContain('Items');
    expect(labels).toContain('Welcome');
  });

  it('shows the expiry as icon plus text and removes it, with one outcome block, once applied', async () => {
    const card = blueprint([{ title: 'Home', route: '/', intro: 'Hi' }]);
    setup(() => [{ name: 't1', tool: 'x', tool_result: JSON.stringify(card) }]);
    new Function(resultCardJs)();
    handlers[card.confirm.method] = () => ({ version: 1, status: 'draft_created', app: 'sm', pages: [{ name: 'home', route: '/' }], preview_url: '/dev/sm' });
    await say('make an app');
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-expiry')).toBeTruthy());
    const expiry = root().querySelector('.huf-deskai-expiry') as HTMLElement;
    expect(expiry.querySelector('svg')).toBeTruthy();
    expect(expiry.textContent).toMatch(/Approval expires in \d+:\d\d/);
    btn(/Create draft/).click();
    await vi.waitFor(() => expect(root().querySelector('.huf-dr-card')).toBeTruthy());
    expect(root().querySelector('.huf-deskai-expiry')).toBeNull();
    expect(root().textContent).not.toContain('Approval expires');
    // the result card carries the Applied summary; no separate banner stacks above it
    expect(root().querySelector('.huf-dr-summary')!.textContent).toContain('Studio draft saved');
    expect((root().querySelector('.huf-deskai-note--success') as HTMLElement).hidden).toBe(true);
  });
});
