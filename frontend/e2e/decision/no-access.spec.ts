import { test, expect } from '@playwright/test';
import { SITE_ORIGIN } from './helpers';

// Run as a user without decision capabilities (e.g. a Huf Viewer): HUF_E2E_USER / HUF_E2E_PASS.
// Every decision page must show the app's own no-access screen with a way back, never a bare 403.
const PAGES = ['/decision-models', '/decision-models/setup', '/decisions', '/decision-policies',
  '/decision-evals', '/executions/decisions/none'];

for (const p of PAGES) {
  test(`no-access screen on ${p}`, async ({ page }) => {
    const calls: string[] = [];
    page.on('request', (r) => { if (r.url().includes('huf.ai.decision')) calls.push(r.url()); });
    const res = await page.goto(`${SITE_ORIGIN}/huf${p}`);
    expect(res?.status(), 'shell must boot, not a 403').toBe(200);
    await expect(page.getByText(/part of your role|don't have access/i).first()).toBeVisible();
    await expect(page.getByRole('link', { name: /back|go to/i }).first()).toBeVisible();
    await expect(page.getByText('Not Permitted')).toHaveCount(0);
    expect(calls, 'no decision data fetched before the guard').toEqual([]);
  });
}
