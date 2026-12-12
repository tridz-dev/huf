import os from 'node:os';
import path from 'node:path';
import { test, expect, login, gotoApp, sendMessage, ADMIN_USER } from './helpers';

// LIVE smoke (real provider, no mock LLM). Run only against the dedicated live site:
//   PW_BASE_URL=http://live.localhost:8590 CHAT_E2E_SKIP_SEED=1 \
//   CHAT_E2E_PASSWORD=<live password> npx playwright test -c e2e/chat-e2e/playwright.config.ts live-smoke
// Users and agents come from the live site setup (Live Stream Agent, live.chat@example.com).
const EVIDENCE = process.env.LIVE_EVIDENCE_DIR || path.join(os.homedir(), 'Code/Huf/workspace/Tracks/ChatE2EAudit/evidence/live');
const LIVE_USER = 'live.chat@example.com';
const AGENT = 'Live Stream Agent';

test.skip(!/live\.localhost/.test(process.env.PW_BASE_URL || ''), 'live smoke only runs against live.localhost');

for (const user of [ADMIN_USER, LIVE_USER]) {
  test(`L6 live streamed reply as ${user}`, async ({ page }) => {
    await login(page, user);
    // Non-admin (chat-only) users get the /ui/chat shell; /huf/chat is 403 for them.
    const route = user === ADMIN_USER ? '/chat/new' : '/ui/chat';
    await gotoApp(page, `${route}?agent=${encodeURIComponent(AGENT)}`);
    // Spelling "cat" backwards: the expected reply ("tac") is not in the prompt, so it cannot be an echo.
    const streamResp = page.waitForResponse((r) => r.url().includes('/huf/stream/') && r.request().method() === 'POST', { timeout: 30_000 });
    await sendMessage(page, 'Spell the word cat backwards. Reply with only the result.');
    const resp = await streamResp;
    expect(resp.headers()['content-type'] || '').toContain('text/event-stream');
    await expect(page.getByText('tac', { exact: false }).first()).toBeVisible({ timeout: 60_000 });
    await expect(page).toHaveURL(/\/huf\/(ui\/)?chat\/(?!new)[^/?]+/, { timeout: 30_000 });
    await page.screenshot({ path: path.join(EVIDENCE, `L6-live-chat-${user.startsWith('Admin') ? 'admin' : 'nonadmin'}.png`) });
  });
}
