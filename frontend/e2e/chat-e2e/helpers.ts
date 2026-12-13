import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { expect as pwExpect, test as base, type Page } from '@playwright/test';

const BENCH = process.env.CHAT_E2E_BENCH_DIR || path.join(os.homedir(), 'frappe/benches/chate2e-main');
const MIME: Record<string, string> = {
  '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
  '.gif': 'image/gif', '.webp': 'image/webp', '.ico': 'image/x-icon', '.woff': 'font/woff',
  '.woff2': 'font/woff2', '.ttf': 'font/ttf', '.map': 'application/json', '.html': 'text/html',
};

/**
 * The harness bench runs plain gunicorn (no nginx, no werkzeug static
 * middleware), so /assets/* is a 404 on the server. This fixture serves
 * /assets/* straight from <bench>/sites/assets so the real login page and the
 * built SPA load. Set CHAT_E2E_SERVER_STATICS=1 if the server serves statics itself.
 */
export const test = base.extend({
  context: async ({ context }, use) => {
    if (!process.env.CHAT_E2E_SERVER_STATICS) {
      await context.route('**/assets/**', async (route) => {
        const url = new URL(route.request().url());
        const file = path.join(BENCH, 'sites', decodeURIComponent(url.pathname));
        if (!file.startsWith(path.join(BENCH, 'sites', 'assets')) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
          return route.continue();
        }
        await route.fulfill({
          status: 200,
          body: fs.readFileSync(file),
          contentType: MIME[path.extname(file).toLowerCase()] || 'application/octet-stream',
        });
      });
    }
    await use(context);
  },
});


export const PASSWORD = process.env.CHAT_E2E_PASSWORD || 'E2e!Harness-2026-x';
export const FULL_USER = 'e2e.full@example.com';
export const CHAT_USER = 'e2e.chat@example.com';
export const ADMIN_USER = 'Administrator';

export type Scheme = 'light' | 'dark';

/** Real Frappe login form (/login), then wait for the session cookie. */
export async function login(page: Page, user = FULL_USER, password = PASSWORD) {
  await page.goto('/login');
  await page.locator('#login_email').fill(user);
  await page.locator('#login_password').fill(password);
  await page.locator('#login_password').press('Enter');
  await page.waitForURL((u) => !u.pathname.startsWith('/login'), { timeout: 30_000 });
}

/** Force the app colour scheme before any page script runs. */
export async function setScheme(page: Page, scheme: Scheme) {
  await page.addInitScript((s) => {
    try { localStorage.setItem('huf.color-scheme', s); } catch { /* ignore */ }
  }, scheme);
}

/** Navigate to an app route (router basename is /huf). */
export async function gotoApp(page: Page, route: string) {
  await page.goto(`/huf${route}`);
  await page.waitForLoadState('networkidle').catch(() => {});
}

export function composer(page: Page) {
  return page.locator('textarea').last();
}

export async function sendMessage(page: Page, text: string) {
  const box = composer(page);
  await pwExpect(box).toBeVisible();
  await box.fill(text);
  await page.getByRole('button', { name: 'Send message' }).click();
}

export const expect = pwExpect;
