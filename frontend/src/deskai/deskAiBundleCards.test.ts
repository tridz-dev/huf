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
let calls: Call[];
let handlers: Record<string, (body: any) => unknown>;

const failure = (excType: string, message: string) => ({
  ok: false,
  data: { exc_type: excType, exc: 'x', _server_messages: JSON.stringify([JSON.stringify({ message })]) },
});

function setup(opts: { doctype: string; docname: string; doc: Record<string, unknown>; allowed: string[] }) {
  const modified = '2026-01-01 10:00:00';
  const form = {
    doctype: opts.doctype,
    doc: { name: opts.docname, modified, ...opts.doc },
    is_dirty: () => false,
    has_perm: () => true,
  };
  Object.assign(window, {
    cur_frm: form,
    frappe: {
      boot: { site_name: 'site.test' },
      session: { user: 'admin@example.com' },
      csrf_token: 'tok',
      get_route: () => ['Form', opts.doctype, opts.docname],
      router: { on: () => {} },
      model: { can_create: () => true },
    },
  });
  calls = [];
  handlers = {
    'huf.ai.deskai.runtime_api.bootstrap': (body) => ({
      settings: {
        version: 1, enabled: true, default_agent: null, allowed_actions: opts.allowed,
        launcher_position: 'Bottom Right', launcher_style: 'Icon Only', voice_enabled: false,
      },
      context: body.context,
    }),
  };
  vi.stubGlobal('fetch', async (url: string, init: { body: string }) => {
    const method = new URL(String(url), 'http://x').pathname.split('/').pop() as string;
    const body = JSON.parse(init.body);
    calls.push({ method, body });
    const handler = handlers[method];
    if (!handler) return { ok: false, json: async () => failure('ValidationError', 'unhandled').data };
    const out = handler(body) as any;
    if (out && out.ok === false) return { ok: false, json: async () => out.data };
    return { ok: true, json: async () => ({ message: out }) };
  });
  document.body.replaceChildren();
  new Function(bundle)();
  return modified;
}

const root = () => document.getElementById('huf-deskai-root') as HTMLElement;
const ready = () => vi.waitFor(() => expect(root()).toBeTruthy());
const button = (name: string | RegExp) =>
  [...root().querySelectorAll('button')].find((b) =>
    typeof name === 'string' ? b.textContent === name : name.test(b.textContent ?? '')
  ) as HTMLButtonElement;
function type(label: string, value: string) {
  const input = [...root().querySelectorAll('label')].find((l) => l.textContent?.startsWith(label))
    ?.control as HTMLInputElement;
  input.value = value;
  input.dispatchEvent(new Event('input', { bubbles: true }));
}
const click = async (name: string | RegExp) => {
  button(name).click();
  await vi.waitFor(() => expect(root().querySelector('button[disabled]:not(.huf-deskai-close)')).toBeNull());
};

beforeEach(() => {
  vi.spyOn(console, 'debug').mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

describe('DeskAI typed review cards', () => {
  it('marks required fields and gives each an example placeholder', async () => {
    setup({ doctype: 'Module Def', docname: 'Claims', doc: {}, allowed: ['desk_page_register'] });
    handlers['huf.ai.deskai.page_action_api.check_desk_page_eligibility'] = () => ({ version: 1, eligible: true, denied: [] });
    await ready();
    const inputs = [...root().querySelectorAll('.huf-deskai-action input.huf-deskai-input')] as HTMLInputElement[];
    expect(inputs.length).toBe(4);
    for (const input of inputs) {
      expect(input.required).toBe(true);
      expect(input.getAttribute('aria-required')).toBe('true');
      expect(input.placeholder).not.toBe('');
    }
  });

  it('registers a Desk page through propose then explicit confirm', async () => {
    const modified = setup({ doctype: 'Module Def', docname: 'Claims', doc: {}, allowed: ['desk_page_register'] });
    handlers['huf.ai.deskai.page_action_api.check_desk_page_eligibility'] = () => ({ version: 1, eligible: true, denied: [] });
    const review = {
      version: 1, approval_id: 'ap1', module: 'Claims', module_revision: modified, page_name: 'claim-queue',
      title: 'Claim queue', island: 'claims.queue', island_js: '/a.js', roles: ['System Manager'], route: '/app/claim-queue',
    };
    handlers['huf.ai.deskai.page_action_api.propose_desk_page'] = () => review;
    handlers['huf.ai.deskai.page_action_api.confirm_desk_page'] = () => ({
      ...review, status: 'registered_verified', verified: { route: '/app/claim-queue' },
    });
    await ready();
    expect(button('Register Desk page')).toBeUndefined();
    type('Page name', 'claim-queue');
    type('Title', 'Claim queue');
    type('Island', 'claims.queue');
    type('Roles', 'System Manager');
    await click('Review Desk page');
    const propose = calls.find((c) => c.method.endsWith('propose_desk_page'))!;
    expect(propose.body.payload.action).toMatchObject({
      kind: 'desk_page_register', expected_revision: modified,
      args: { module: 'Claims', page_name: 'claim-queue', roles: ['System Manager'] },
    });
    expect(root().textContent).toContain('/app/claim-queue');
    expect(calls.some((c) => c.method.endsWith('confirm_desk_page'))).toBe(false);
    await click('Register Desk page');
    const confirm = calls.find((c) => c.method.endsWith('confirm_desk_page'))!;
    expect(confirm.body.payload.approval_id).toBe('ap1');
    expect(root().textContent).toContain('registered and verified at /app/claim-queue');
  });

  it('shows denied-state reasons and blocks review', async () => {
    setup({ doctype: 'Module Def', docname: 'Claims', doc: {}, allowed: ['desk_page_register'] });
    handlers['huf.ai.deskai.page_action_api.check_desk_page_eligibility'] = () => ({
      version: 1, eligible: false,
      denied: [{ code: 'developer_mode_off', message: 'x' }, { code: 'administrator_required', message: 'y' }],
    });
    await ready();
    const denied = await vi.waitFor(() => {
      const el = root().querySelector('.huf-deskai-denied') as HTMLElement;
      expect(el.hidden).toBe(false);
      return el;
    });
    expect(denied.getAttribute('role')).toBe('alert');
    expect(denied.textContent).toContain('developer mode is on');
    expect(denied.textContent).toContain('Only the Administrator');
    expect(button('Review Desk page').disabled).toBe(true);
  });

  it('shows a refused proposal beside the buttons and offers no confirm', async () => {
    setup({ doctype: 'Module Def', docname: 'Claims', doc: {}, allowed: ['desk_page_register'] });
    handlers['huf.ai.deskai.page_action_api.check_desk_page_eligibility'] = () => ({ version: 1, eligible: true, denied: [] });
    handlers['huf.ai.deskai.page_action_api.propose_desk_page'] = () =>
      failure('ValidationError', 'A Desk page with that name already exists');
    await ready();
    type('Page name', 'claim-queue');
    await click('Review Desk page');
    const error = root().querySelector('.huf-deskai-publish-actions .huf-deskai-publish-error') as HTMLElement;
    expect(error.textContent).toBe('A Desk page with that name already exists');
    expect(error.getAttribute('role')).toBe('alert');
    const confirm = root().querySelector('.huf-deskai-publish-actions button:nth-child(2)') as HTMLButtonElement;
    expect(confirm.hidden).toBe(true);
    expect(button('Review Desk page').hidden).toBe(false);
  });

  it('labels the Web Page confirmation by what will happen to visibility', async () => {
    const modified = setup({
      doctype: 'Web Template', docname: 'Hero',
      doc: { fields: [
        { fieldname: 'heading', fieldtype: 'Data', label: 'Heading', reqd: 1 },
        { fieldname: 'sb', fieldtype: 'Section Break' },
        { fieldname: 'script', fieldtype: 'Code' },
      ] },
      allowed: ['web_page_create'],
    });
    const review = (published: boolean) => ({
      version: 1, approval_id: 'w1', template: 'Hero', template_revision: modified, title: 'Home', route: 'home',
      published, values: { heading: 'Hello' },
    });
    handlers['huf.ai.deskai.webpage_action_api.propose_web_page_create'] = (b) => review(b.payload.action.args.published);
    await ready();
    expect(root().textContent).toContain('Heading (required)');
    expect(root().textContent).not.toContain('script');
    type('Page title', 'Home');
    type('Route', 'home');
    type('Heading', 'Hello');
    await click('Review Web Page');
    expect(button('Create unpublished Web Page')).toBeTruthy();
    expect(root().textContent).toContain('Nobody until it is published');
    expect(calls.find((c) => c.method.endsWith('propose_web_page_create'))!.body.payload.action.args)
      .toEqual({ title: 'Home', route: 'home', published: false, values: { heading: 'Hello' } });
    await click('Cancel');
    (root().querySelector('input[type=checkbox]') as HTMLInputElement).click();
    await click('Review Web Page');
    expect(button('Create and publish Web Page')).toBeTruthy();
    expect(root().textContent).toContain('Anyone who can open the website');
  });

  it('shows a permission failure on confirm and requires a fresh review', async () => {
    const modified = setup({
      doctype: 'Report', docname: 'Open claims',
      doc: { report_type: 'Report Builder', is_standard: 'No', ref_doctype: 'Claim',
        json: JSON.stringify({ fields: [['name', 'Claim']], filters: [['Claim', 'status', '=', 'Open']], page_length: 20 }) },
      allowed: ['report_builder_save'],
    });
    handlers['huf.ai.deskai.report_action_api.propose_report_save'] = () => ({
      version: 1, approval_id: 'r1', report_name: 'Open claims', ref_doctype: 'Claim', exists: true,
      reviewed_revision: modified, fields: ['name'], removed_fields: ['secret'], filters: [['status', '=', 'Open']],
      order_by: null, page_length: 20, settings_sha256: 'h',
      preview: { columns: ['name'], rows: [['CL-1']] },
    });
    handlers['huf.ai.deskai.report_action_api.confirm_report_save'] = () =>
      failure('PermissionError', 'Insufficient Permissions for editing Report');
    await ready();
    await click('Review report');
    const args = calls.find((c) => c.method.endsWith('propose_report_save'))!.body.payload.action.args;
    expect(args).toMatchObject({ report_name: 'Open claims', fields: ['name'], filters: [['status', '=', 'Open']] });
    expect(root().textContent).toContain('Hidden from you, dropped');
    expect(root().querySelector('.huf-deskai-preview-table')?.textContent).toContain('CL-1');
    await click('Save report');
    expect(root().querySelector('.huf-deskai-review-note')?.textContent)
      .toContain('Not applied. Insufficient Permissions for editing Report');
    expect(visible(root().querySelector('.huf-deskai-publish-error'))).toBe(false);
    expect(button('Review again').hidden).toBe(false);
    expect(button('Save report').hidden).toBe(true);
  });

  const reportSetup = () => {
    const modified = setup({
      doctype: 'Report', docname: 'Open claims',
      doc: { report_type: 'Report Builder', is_standard: 'No', ref_doctype: 'Claim',
        json: JSON.stringify({ fields: [['name', 'Claim']], filters: [], page_length: 20 }) },
      allowed: ['report_builder_save'],
    });
    handlers['huf.ai.deskai.report_action_api.propose_report_save'] = () => ({
      version: 1, approval_id: 'r1', report_name: 'Open claims', ref_doctype: 'Claim', exists: true,
      reviewed_revision: modified, fields: ['name'], removed_fields: [], filters: [],
      order_by: null, page_length: 20, settings_sha256: 'h', preview: { columns: ['name'], rows: [['CL-1']] },
    });
    return modified;
  };
  const visible = (el: Element | null) => {
    for (let node = el; node && !node.classList.contains('huf-deskai-action'); node = node.parentElement) {
      if ((node as HTMLElement).hidden) return false;
    }
    return !!el;
  };

  it('keeps the reviewed details visible after a failed confirm', async () => {
    const modified = reportSetup();
    handlers['huf.ai.deskai.report_action_api.confirm_report_save'] = () => failure('ValidationError', 'Disk full');
    await ready();
    await click('Review report');
    await click('Save report');
    expect(visible(root().querySelector('.huf-deskai-diff'))).toBe(true);
    expect(root().querySelector('.huf-deskai-diff')?.textContent).toContain('Open claims');
    expect(visible(root().querySelector('.huf-deskai-preview-table'))).toBe(true);
    expect(visible(root().querySelector('.huf-deskai-fields'))).toBe(false);
    expect(root().querySelector('.huf-deskai-review-note')?.textContent).toContain(modified);
    expect(root().textContent).toContain(`Report Open claims · Revision ${modified}`);
    expect(button('Save report').hidden).toBe(true);
    expect(button('Review again').hidden).toBe(false);
  });

  it('keeps the review on a stale revision and re-proposes against the current one', async () => {
    const modified = reportSetup();
    handlers['huf.ai.deskai.report_action_api.confirm_report_save'] = () =>
      failure('TimestampMismatchError', 'Document has been modified');
    await ready();
    await click('Review report');
    await click('Save report');
    const note = root().querySelector('.huf-deskai-review-note') as HTMLElement;
    expect(note.textContent).toContain(`Reviewed at revision ${modified}`);
    expect(note.textContent).toContain('no longer current');
    expect(visible(root().querySelector('.huf-deskai-diff'))).toBe(true);
    const newer = '2026-01-02 09:00:00';
    (window as any).cur_frm.reload_doc = async () => { (window as any).cur_frm.doc.modified = newer; };
    await click('Review again');
    const proposes = calls.filter((c) => c.method.endsWith('propose_report_save'));
    expect(proposes.at(-1)!.body.payload.action.expected_revision).toBe(newer);
  });

  it('shows exactly one message after a failed confirm', async () => {
    reportSetup();
    handlers['huf.ai.deskai.report_action_api.confirm_report_save'] = () =>
      failure('TimestampMismatchError', 'x');
    await ready();
    await click('Review report');
    await click('Save report');
    const err = root().querySelector('.huf-deskai-publish-error') as HTMLElement;
    const status = [...root().querySelectorAll('.huf-deskai-action .huf-deskai-status')] as HTMLElement[];
    const note = root().querySelector('.huf-deskai-review-note') as HTMLElement;
    expect(visible(note)).toBe(true);
    expect(note.textContent).toMatch(/^Not applied\. This document changed after your review/);
    expect(visible(err)).toBe(false);
    expect(status.filter((s) => visible(s) && s.textContent)).toHaveLength(0);
  });

  it('puts the failure reason in the top banner and scrolls it and Review again into view', async () => {
    reportSetup();
    handlers['huf.ai.deskai.report_action_api.confirm_report_save'] = () => failure('ValidationError', 'Disk full');
    const scrolled: Element[] = [];
    (HTMLElement.prototype as any).scrollIntoView = function () { scrolled.push(this); };
    await ready();
    await click('Review report');
    await click('Save report');
    const note = root().querySelector('.huf-deskai-review-note') as HTMLElement;
    expect(note.textContent).toContain('Not applied. Disk full');
    expect(visible(root().querySelector('.huf-deskai-publish-error'))).toBe(false);
    expect(scrolled).toContain(note);
    expect(scrolled).toContain(button('Review again'));
    expect(visible(root().querySelector('.huf-deskai-diff'))).toBe(true);
    delete (HTMLElement.prototype as any).scrollIntoView;
  });

  describe('Studio publish card', () => {
    const publishSetup = () => {
      const modified = setup({
        doctype: 'Studio Page', docname: 'claims-home',
        doc: { studio_app: 'Claims', page_title: 'Claims home', route: '/home', allow_guest: 0,
          draft_blocks: JSON.stringify([{ blockId: 'root', children: [] }]) },
        allowed: ['studio_publish_page'],
      });
      handlers['frappe.client.get_doc_permissions'] = () => ({ permissions: { read: 1, write: 1 } });
      handlers['frappe.client.get_value'] = () => ({ route: 'claims', is_standard: 0 });
      handlers['huf.ai.deskai.studio_publish_api.propose_studio_publish'] = () => ({
        version: 1, approval_id: 'p1', page_name: 'claims-home', reviewed_revision: modified,
        app_route: 'claims', page_route: '/home', allow_guest: false,
      });
      return modified;
    };
    const card = () => root().querySelector('.huf-deskai-publish') as HTMLElement;
    const readyCard = () => vi.waitFor(() => expect(card()).toBeTruthy());

    it('keeps its review, target and a single error after a failed confirm, and brings the card into view', async () => {
      const modified = publishSetup();
      handlers['huf.ai.deskai.studio_publish_api.confirm_studio_publish'] = () => failure('ValidationError', 'Route already taken');
      const scroll = vi.fn();
      (HTMLElement.prototype as any).scrollIntoView = scroll;
      await ready();
      await readyCard();
      await click(/Review publish of/);
      expect(root().querySelector('.huf-deskai-diff')?.textContent).toContain('/claims/home');
      await click(/^Publish Claims home$/);
      expect((root().querySelector('.huf-deskai-diff') as HTMLElement).hidden).toBe(false);
      expect(root().querySelector('.huf-deskai-diff')?.textContent).toContain('/claims/home');
      expect(root().querySelector('.huf-deskai-draft-target')?.textContent).toBe(`Claims · Revision ${modified}`);
      expect(root().querySelector('.huf-deskai-review-note')?.textContent).toBe(`Not published. Reviewed at revision ${modified}.`);
      expect((root().querySelector('.huf-deskai-publish-error') as HTMLElement).textContent).toBe('Route already taken');
      expect(button(/^Publish Claims home$/).hidden).toBe(true);
      expect(button('Review again').hidden).toBe(false);
      expect(scroll).toHaveBeenCalledWith({ block: 'start' });
      delete (HTMLElement.prototype as any).scrollIntoView;
    });

    it('keeps the review on a stale confirm and says the revision is no longer current', async () => {
      const modified = publishSetup();
      handlers['huf.ai.deskai.studio_publish_api.confirm_studio_publish'] = () => failure('TimestampMismatchError', 'x');
      await ready();
      await readyCard();
      await click(/Review publish of/);
      await click(/^Publish Claims home$/);
      expect(root().querySelector('.huf-deskai-review-note')?.textContent).toContain(`Reviewed at revision ${modified}, which is no longer current`);
      expect((root().querySelector('.huf-deskai-diff') as HTMLElement).hidden).toBe(false);
      expect(button('Review again').hidden).toBe(false);
    });
  });

  describe('Studio restore card', () => {
    const PUBLISHED = '2026-01-01 10:09:00';
    const RESTORE = 'huf.ai.deskai.restore.studio_restore_api';
    const restoreSetup = (allowed: string[], available = true) => {
      const modified = setup({
        doctype: 'Studio Page', docname: 'claims-home',
        doc: { studio_app: 'Claims', page_title: 'Claims home', route: '/home', allow_guest: 0,
          draft_blocks: JSON.stringify([{ blockId: 'root', children: [] }]) },
        allowed,
      });
      const form = (window as any).cur_frm;
      form.reload_doc = async () => { form.doc.modified = PUBLISHED; };
      handlers['frappe.client.get_doc_permissions'] = () => ({ permissions: { read: 1, write: 1 } });
      handlers['frappe.client.get_value'] = () => ({ route: 'claims', is_standard: 0 });
      handlers['huf.ai.deskai.studio_publish_api.propose_studio_publish'] = () => ({
        version: 1, approval_id: 'p1', page_name: 'claims-home', reviewed_revision: modified,
        app_route: 'claims', page_route: '/home', allow_guest: false,
      });
      handlers['huf.ai.deskai.studio_publish_api.confirm_studio_publish'] = () => ({
        version: 1, status: 'published_unverified', page_name: 'claims-home', verification_error: 'route 502',
        remediation: 'Check it.', live_visibility: 'signed_in_users', stored_revision: PUBLISHED,
        restore: available ? { available: true, source_approval_id: 'p1', published_revision: PUBLISHED }
          : { available: false, reason: 'the page had no published revision before this publish' },
      });
      handlers[`${RESTORE}.propose_studio_restore`] = () => ({
        version: 1, approval_id: 'r1', page_name: 'claims-home', reviewed_revision: PUBLISHED,
        app_route: 'claims', page_route: '/home', allow_guest: false, restore_sha256: 'a'.repeat(64),
      });
    };
    const toUnverified = async () => {
      await ready();
      await vi.waitFor(() => expect(root().querySelector('.huf-deskai-publish')).toBeTruthy());
      await click(/Review publish of/);
      await click(/^Publish Claims home$/);
    };

    it('offers Restore previous revision on the unverified state and confirms only after its own review', async () => {
      restoreSetup(['studio_publish_page', 'studio_restore_page']);
      await toUnverified();
      expect(root().textContent).toContain('NOT verified');
      await click(/^Restore previous revision$/);
      expect(calls.filter((c) => c.method === `${RESTORE}.confirm_studio_restore`)).toHaveLength(0);
      expect(root().textContent).toContain('Previous revision aaaaaaaaaaaa');
      const proposed = calls.find((c) => c.method === `${RESTORE}.propose_studio_restore`)!.body.payload;
      expect(proposed.action).toMatchObject({ kind: 'studio_restore_page', expected_revision: PUBLISHED,
        args: { app_name: 'Claims', source_approval_id: 'p1' } });
      handlers[`${RESTORE}.confirm_studio_restore`] = () => ({
        version: 1, status: 'restored_verified', served: { served_sha256: 'x', route: '/claims/home' },
      });
      await click(/^Confirm restore$/);
      expect(calls.find((c) => c.method === `${RESTORE}.confirm_studio_restore`)!.body.payload.approval_id).toBe('r1');
      expect(root().textContent).toContain('restored and verified live at /claims/home');
      expect(root().textContent).not.toMatch(/Previous revision restored but NOT/);
    });

    it('shows the server refusal when the page changed after the publish, without reloading the form', async () => {
      restoreSetup(['studio_publish_page', 'studio_restore_page']);
      await toUnverified();
      const reload = vi.fn(async () => {});
      (window as any).cur_frm.reload_doc = reload;
      handlers[`${RESTORE}.propose_studio_restore`] = () => failure('ValidationError',
        'The page changed after it was published, so the previous revision will not be restored over newer work');
      await click(/^Restore previous revision$/);
      expect(reload).not.toHaveBeenCalled();
      expect(root().textContent).toContain('changed after it was published');
      expect(calls.some((c) => c.method === `${RESTORE}.confirm_studio_restore`)).toBe(false);
    });

    it('shows a server refusal without claiming the restore happened', async () => {
      restoreSetup(['studio_publish_page', 'studio_restore_page']);
      await toUnverified();
      await click(/^Restore previous revision$/);
      handlers[`${RESTORE}.confirm_studio_restore`] = () => failure('ValidationError', 'Restore is disabled');
      await click(/^Confirm restore$/);
      expect(root().textContent).toContain('Restore is disabled');
      expect(root().textContent).not.toContain('restored and verified');
    });

    it('does not offer the button without the restore permission or without a previous revision', async () => {
      restoreSetup(['studio_publish_page']);
      await toUnverified();
      expect(root().textContent).toContain('needs the Studio restore permission');
      expect(button(/^Restore previous revision$/).hidden).toBe(true);
    });

    it('explains there is nothing to restore when the page was not live before', async () => {
      restoreSetup(['studio_publish_page', 'studio_restore_page'], false);
      await toUnverified();
      expect(root().textContent).toContain('Nothing to restore');
      expect(button(/^Restore previous revision$/).hidden).toBe(true);
    });
  });

  it('does not offer a card unless its action is allowed', async () => {
    setup({ doctype: 'Module Def', docname: 'Claims', doc: {}, allowed: ['studio_publish_page'] });
    await ready();
    expect(root().querySelector('.huf-deskai-action')).toBeNull();
  });
});
