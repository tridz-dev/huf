import { test, expect, type APIRequestContext } from '@playwright/test';
import { callMethod, RUN_ID, SITE_ORIGIN, shot } from './helpers';

// Optional spec (opt in with HUF_E2E_ROLE_MATRIX=1, needs an admin session). Creates two throwaway
// users, one holding only the Frappe role Huf Admin and one with that role plus a stored
// Huf User Role row (Huf Gateway User), and checks that every decision screen shows its main
// content for both and that capability resolution is identical. Users are removed afterwards.
// The standalone version with screenshot md5 evidence lives in the decision-swarm workspace
// (qa/admin_row_check.mjs).
const ENABLED = process.env.HUF_E2E_ROLE_MATRIX === '1';
const PASSWORD = `Aa1!${RUN_ID}${Math.random().toString(36).slice(2, 12)}`;
const USERS = [
  { key: 'norow', email: `qa-rolematrix-norow-${RUN_ID}@example.com`, withRow: false },
  { key: 'withrow', email: `qa-rolematrix-withrow-${RUN_ID}@example.com`, withRow: true },
];

async function csrf(request: APIRequestContext) {
  const c = (await request.storageState()).cookies.find((x) => x.name === 'csrf_token');
  return c ? decodeURIComponent(c.value) : '';
}

async function resource(request: APIRequestContext, verb: 'get' | 'post' | 'delete', path: string, data?: unknown) {
  const headers = { 'X-Frappe-CSRF-Token': await csrf(request) };
  const url = `${SITE_ORIGIN}/api/resource/${path}`;
  const res = verb === 'get' ? await request.get(url, { params: data as Record<string, string> }) : await request[verb](url, { data, headers });
  let body: { data?: { name: string }[] } | null = null;
  try { body = await res.json(); } catch { /* non-json */ }
  return { status: res.status(), body };
}

async function firstName(request: APIRequestContext, doctype: string, filters?: unknown) {
  const r = await resource(request, 'get', encodeURIComponent(doctype), {
    fields: '["name"]', limit_page_length: '1', order_by: 'creation desc', ...(filters ? { filters: JSON.stringify(filters) } : {}),
  });
  return (r.body?.data?.[0]?.name as string | undefined) ?? null;
}

test.describe('role matrix: Huf Admin with and without a stored row', () => {
  test.skip(!ENABLED, 'set HUF_E2E_ROLE_MATRIX=1 to run');
  test.describe.configure({ mode: 'serial' });

  let targets: { call: string | null; policy: string | null; evalSet: string | null; flow: string | null };

  test.beforeAll(async ({ playwright }) => {
    const admin = await playwright.request.newContext({ storageState: '.auth/decision-user.json' });
    targets = {
      call: await firstName(admin, 'Decision Call'),
      policy: await firstName(admin, 'Decision Policy'),
      evalSet: await firstName(admin, 'Decision Eval Set'),
      flow: await firstName(admin, 'Flow Definition'),
    };
    for (const u of USERS) {
      const made = await resource(admin, 'post', 'User', {
        email: u.email, first_name: 'QA', last_name: u.key, send_welcome_email: 0, enabled: 1,
        user_type: 'System User', new_password: PASSWORD, roles: [{ role: 'Huf Admin' }],
      });
      expect(made.status, `create ${u.key}`).toBeLessThan(300);
      const stale = await resource(admin, 'get', 'Huf%20User%20Role', { filters: JSON.stringify([['user', '=', u.email]]), fields: '["name"]' });
      for (const row of stale.body?.data ?? []) await resource(admin, 'delete', `Huf%20User%20Role/${encodeURIComponent(row.name)}`);
      if (u.withRow) {
        const row = await resource(admin, 'post', 'Huf%20User%20Role', { user: u.email, huf_role: 'Huf Gateway User', enabled: 1 });
        expect(row.status, 'stored row').toBeLessThan(300);
      }
    }
    await admin.dispose();
  });

  test.afterAll(async ({ playwright }) => {
    const admin = await playwright.request.newContext({ storageState: '.auth/decision-user.json' });
    for (const u of USERS) {
      const rows = await resource(admin, 'get', 'Huf%20User%20Role', { filters: JSON.stringify([['user', '=', u.email]]), fields: '["name"]' });
      for (const row of rows.body?.data ?? []) await resource(admin, 'delete', `Huf%20User%20Role/${encodeURIComponent(row.name)}`);
      await resource(admin, 'delete', `User/${encodeURIComponent(u.email)}`);
    }
    await admin.dispose();
  });

  for (const u of USERS) {
    test(`capabilities resolve to Huf Manager (${u.key})`, async ({ playwright }) => {
      const ctx = await playwright.request.newContext();
      const login = await ctx.post(`${SITE_ORIGIN}/api/method/login`, { data: { usr: u.email, pwd: PASSWORD } });
      expect(login.status()).toBe(200);
      const me = await callMethod<{ user: string; huf_role: string; capabilities: string[] }>(ctx, 'huf.permissions.get_me');
      expect(me.message!.user).toBe(u.email);
      expect(me.message!.huf_role).toBe('Huf Manager');
      for (const c of ['decision.admin', 'decision.author', 'decision.run']) expect(me.message!.capabilities).toContain(c);
      const dec = await callMethod<{ can_run: boolean; can_author: boolean; can_admin: boolean }>(ctx, 'huf.ai.decision.api.read.get_decision_capabilities');
      expect([dec.message!.can_run, dec.message!.can_author, dec.message!.can_admin]).toEqual([true, true, true]);
      await ctx.dispose();
    });

    test(`every decision screen shows its content (${u.key})`, async ({ browser }, info) => {
      const ctx = await browser.newContext({ storageState: undefined });
      const login = await ctx.request.post(`${SITE_ORIGIN}/api/method/login`, { data: { usr: u.email, pwd: PASSWORD } });
      expect(login.status()).toBe(200);
      const page = await ctx.newPage();
      const errors: string[] = [];
      page.on('pageerror', (e) => errors.push(e.message));
      const screens: { id: string; path: string; heading: RegExp | null; main: () => ReturnType<typeof page.locator> }[] = [
        { id: 'models', path: '/decision-models', heading: /Decision models/i, main: () => page.getByRole('heading', { name: /Decision models/i }) },
      ];
      if (targets.call) screens.push({ id: 'call', path: `/executions/decisions/${targets.call}`, heading: /Decision Call/i, main: () => page.getByText(targets.call!).first() });
      if (targets.policy) screens.push({ id: 'policies', path: '/decision-policies', heading: /Decisions/i, main: () => page.getByText(targets.policy!).first() });
      if (targets.evalSet) screens.push({ id: 'evals', path: '/decision-evals', heading: /Evaluation sets/i, main: () => page.getByRole('heading', { name: /Evaluation sets/i }) });
      if (targets.flow) screens.push({ id: 'flow', path: `/flows/${targets.flow}`, heading: null, main: () => page.locator('.react-flow').first() });
      for (const s of screens) {
        await page.goto(`${SITE_ORIGIN}/huf${s.path}`);
        await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
        if (s.heading) await expect(page.getByRole('heading', { name: s.heading }).first(), `${s.id} heading`).toBeVisible({ timeout: 20000 });
        await expect(s.main(), `${s.id} main content`).toBeVisible({ timeout: 20000 });
        await expect(page.getByText(/part of your role|don't have access/i), `${s.id} must not be the no-access screen`).toHaveCount(0);
        await shot(page, info, `${u.key}-${s.id}`);
      }
      expect(errors, 'uncaught page errors').toEqual([]);
      await ctx.close();
    });
  }
});
