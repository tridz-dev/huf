import { test } from './helpers';
import { gotoApp, sendMessage } from './helpers';
test('dbg', async ({ page }) => {
  await gotoApp(page, '/chat/new');
  await sendMessage(page, 'V4 artifacts multi [[scenario:artifact_multi]]');
  await page.getByText('Here are four artifacts').waitFor({ timeout: 60000 });
  await page.waitForTimeout(4000);
  await page.screenshot({ path: '/home/ubuntu/Code/Huf/workspace/Tracks/ChatE2EAudit/evidence/after/f2/a1-debug.png' });
  const names = await page.getByRole('button').evaluateAll(els => els.map(e => (e.getAttribute('aria-label')||e.textContent||'').trim().slice(0,40)));
  console.log('BUTTONS', JSON.stringify(names));
});
