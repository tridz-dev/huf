import { expect, type APIRequestContext, type Page, type TestInfo } from '@playwright/test';

export const PHASE = process.env.HUF_E2E_PHASE || 'full';
export const IS_S0 = PHASE === 's0';

export const SITE_ORIGIN = new URL(process.env.HUF_E2E_BASE_URL || 'http://127.0.0.1:8000/huf/').origin;
export const RUN_ID = Date.now().toString(36);

/** Frappe method call from the logged-in session (cookie jar of `request`). */
export async function callMethod<T = any>(
  request: APIRequestContext,
  method: string,
  args: Record<string, unknown> = {},
): Promise<{ status: number; body: any; message: T | undefined }> {
  const csrf = (await request.storageState()).cookies.find((c) => c.name === 'csrf_token');
  const res = await request.post(`${SITE_ORIGIN}/api/method/${method}`, {
    data: args,
    headers: csrf ? { 'X-Frappe-CSRF-Token': decodeURIComponent(csrf.value) } : {},
  });
  let body: any = null;
  try { body = await res.json(); } catch { /* non-json */ }
  return { status: res.status(), body, message: body?.message };
}

/** Open an SPA path and fail on a blank screen or an uncaught page error. */
export async function openPage(page: Page, path: string, heading?: RegExp) {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(path.replace(/^\//, ''));
  await page.waitForLoadState('networkidle', { timeout: 15000 }).catch(() => {});
  await expect(page.locator('body')).not.toBeEmpty();
  if (heading) await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible({ timeout: 15000 });
  expect(errors, `uncaught page errors on ${path}`).toEqual([]);
}

/** Full-page evidence screenshot attached to the report. */
export async function shot(page: Page, info: TestInfo, name: string) {
  const path = info.outputPath(`${name}.png`);
  await page.screenshot({ path, fullPage: true });
  await info.attach(name, { path, contentType: 'image/png' });
}

/** Under the S0 phase a 501 / not_implemented response is an accepted outcome. */
export function acceptableStatus(status: number): boolean {
  return status >= 200 && status < 300 ? true : IS_S0 && (status === 501 || status === 404);
}
