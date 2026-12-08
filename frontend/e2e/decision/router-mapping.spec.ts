import { test, expect } from '@playwright/test';
import { IS_S0, openPage, shot } from './helpers';

// Maps every branch of a policy router in sequence, saves, reloads and checks the mapping survived.
// Guards two regressions: the panel freezing while branches are mapped one after another, and Save
// answering 417 "is not a setting this step supports" for the router's decision settings.
//   HUF_E2E_ROUTER_FLOW  id of a flow with a published-policy router step and at least two other steps
const FLOW = process.env.HUF_E2E_ROUTER_FLOW || '';

test.describe('policy router branch mapping', () => {
  test('map all branches in sequence, save, reload', async ({ page }, info) => {
    test.skip(IS_S0 || !FLOW, 'set HUF_E2E_ROUTER_FLOW to a flow that has a policy router step');
    const saves: number[] = [];
    page.on('response', (r) => {
      if (/flow/i.test(r.url()) && r.request().method() === 'POST' && /save|update/i.test(r.url())) saves.push(r.status());
    });
    await openPage(page, `/flows/${encodeURIComponent(FLOW)}`);
    await page.locator('.react-flow__node', { hasText: /decide|router|decision/i }).first().click();
    const branches = page.locator('[data-testid^="decision-branch-target-"]');
    await expect(branches.first()).toBeVisible({ timeout: 15000 });
    const count = await branches.count();
    expect(count).toBeGreaterThan(1);
    const chosen: string[] = [];
    for (let i = 0; i < count; i++) {
      const trigger = branches.nth(i);
      await trigger.click(); // the panel must stay responsive after each pick
      const options = page.getByRole('option');
      const pick = options.nth(i % (await options.count()));
      chosen.push((await pick.textContent()) || '');
      await pick.click();
      await expect(trigger).toContainText(chosen[i], { timeout: 5000 });
    }
    await shot(page, info, 'router-mapped');
    await page.getByRole('button', { name: /^save/i }).first().click();
    await expect(page.getByText(/not a setting this step supports/i)).toHaveCount(0);
    await expect(page.getByText(/unsaved/i)).toHaveCount(0, { timeout: 15000 });
    expect(saves.every((s) => s < 400), `save statuses ${saves}`).toBeTruthy();
    await page.reload();
    await page.locator('.react-flow__node', { hasText: /decide|router|decision/i }).first().click();
    const again = page.locator('[data-testid^="decision-branch-target-"]');
    for (let i = 0; i < count; i++) await expect(again.nth(i)).toContainText(chosen[i]);
    await shot(page, info, 'router-reloaded');
  });
});
