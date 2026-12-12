import fs from 'node:fs';
import path from 'node:path';
import { test, login, gotoApp, setScheme } from './helpers';

const OUT = process.env.CHAT_E2E_HUFOTHER_DIR || `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/before/huf-other`;

test('t201 other HUF screens 1440 light', async ({ page }) => {
  test.setTimeout(180_000);
  fs.mkdirSync(OUT, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 900 });
  await setScheme(page, 'light');
  await login(page);
  const snap = async (name: string, route: string) => {
    await gotoApp(page, route);
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(OUT, `${name}-light-1440.png`) });
  };
  await snap('dashboard', '/dashboard');
  await snap('agents-list', '/agents');
  await gotoApp(page, '/agents');
  await page.waitForTimeout(1200);
  const link = page.getByText('E2E Assistant', { exact: true }).first();
  if (await link.count()) {
    await link.click();
    await page.waitForLoadState('networkidle').catch(() => {});
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(OUT, 'agent-settings-light-1440.png') });
  }
  await snap('executions', '/executions');
});
