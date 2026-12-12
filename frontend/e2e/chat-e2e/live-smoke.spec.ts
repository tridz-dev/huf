import os from 'node:os';
import path from 'node:path';
import { test, expect, login, gotoApp, sendMessage, ADMIN_USER } from './helpers';

// LIVE smoke (real provider, no mock LLM). Run only against the dedicated live site:
//   PW_BASE_URL=http://live.localhost:8590 CHAT_E2E_SKIP_SEED=1 \
//   CHAT_E2E_PASSWORD=<live password> npx playwright test -c e2e/chat-e2e/playwright.config.ts live-smoke
// Users and agents come from the live site setup (Live Stream Agent, live.chat@example.com).
const EVIDENCE = process.env.LIVE_EVIDENCE_DIR || path.join(os.homedir(), 'Code/Huf/workspace/Tracks/ChatE2EAudit/evidence/live');
const convOf = (u: string) => (u.match(/\/chat\/([^/?#]+)/) || [])[1] || '';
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

// L7-L9: run as the chat-only user (role has NO flows.use). Conversation ids are logged for DB checks.
test.describe('live post-fix (chat-only user)', () => {
  test('L7 chat-only user loads /huf/ui/chat, streams a reply, other pages redirect to chat', async ({ page }) => {
    await login(page, LIVE_USER);
    const r = await page.goto('/huf/ui/chat');
    expect(r?.status()).toBe(200);
    await page.waitForLoadState('networkidle').catch(() => {});
    await page.screenshot({ path: path.join(EVIDENCE, '../after/L7-bare-ui-chat.png') });
    // Bare /ui/chat shows no composer until an agent is picked; open with the agent like L6.
    await gotoApp(page, `/ui/chat?agent=${encodeURIComponent(AGENT)}`);
    const streamResp = page.waitForResponse((x) => x.url().includes('/huf/stream/') && x.request().method() === 'POST', { timeout: 30_000 });
    await sendMessage(page, 'Spell the word dog backwards. Reply with only the result.');
    const resp = await streamResp;
    expect(resp.headers()['content-type'] || '').toContain('text/event-stream');
    await expect(page.getByText('god', { exact: false }).first()).toBeVisible({ timeout: 60_000 });
    await page.screenshot({ path: path.join(EVIDENCE, '../after/L7-chat-only-streamed.png') });
    for (const p of ['/huf', '/huf/agents', '/huf/flows', '/huf/chat/new']) {
      await page.goto(p);
      await page.waitForLoadState('networkidle').catch(() => {});
      expect(new URL(page.url()).pathname, p).toMatch(/^\/huf\/ui\/chat/);
    }
    await page.screenshot({ path: path.join(EVIDENCE, '../after/L7-redirect-to-chat.png') });
  });

  test('L8 Regenerate stores one user message and replaces the reply', async ({ page }) => {
    await login(page, LIVE_USER);
    await gotoApp(page, `/ui/chat?agent=${encodeURIComponent(AGENT)}`);
    await sendMessage(page, 'Give me one random fruit name. Reply with only the name.');
    await expect(page.getByRole('button', { name: 'Regenerate response' }).last()).toBeVisible({ timeout: 60_000 });
    await expect(page).toHaveURL(/\/chat\/(?!new)[^/?]+/, { timeout: 30_000 });
    console.log('L8 conversation', convOf(page.url()));
    await page.screenshot({ path: path.join(EVIDENCE, '../after/L8-before-regenerate.png') });
    const regen = page.waitForResponse((x) => x.url().includes('/huf/stream/') && x.request().method() === 'POST', { timeout: 30_000 });
    await page.getByRole('button', { name: 'Regenerate response' }).last().click();
    await regen;
    await expect(page.getByRole('button', { name: 'Regenerate response' }).last()).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: path.join(EVIDENCE, '../after/L8-after-regenerate.png') });
    expect(await page.getByText('Give me one random fruit name', { exact: false }).count()).toBe(1);
  });

  test('L9 tools-off toggle on a new chat sends no tools, toggle on restores them', async ({ page }) => {
    await login(page, LIVE_USER);
    const ask = 'Use the live_add tool to add 17 and 25, then tell me the sum.';
    await gotoApp(page, `/ui/chat?agent=${encodeURIComponent(AGENT)}`);
    await page.getByRole('button', { name: 'Turn tools off for this chat' }).click();
    await expect(page.getByRole('button', { name: 'Turn tools on for this chat' })).toBeVisible();
    await sendMessage(page, ask);
    await expect(page.getByRole('button', { name: 'Regenerate response' }).last()).toBeVisible({ timeout: 60_000 });
    await expect(page).toHaveURL(/\/chat\/(?!new)[^/?]+/, { timeout: 30_000 });
    console.log('L9 off conversation', convOf(page.url()));
    await expect(page.getByRole('button', { name: 'Turn tools on for this chat' })).toBeVisible();
    await page.screenshot({ path: path.join(EVIDENCE, '../after/L9-tools-off.png') });
    await page.getByRole('button', { name: 'Turn tools on for this chat' }).click();
    await expect(page.getByRole('button', { name: 'Turn tools off for this chat' })).toBeVisible();
    await sendMessage(page, ask);
    await expect(page.getByRole('button', { name: 'Regenerate response' }).last()).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(2500);
    await page.screenshot({ path: path.join(EVIDENCE, '../after/L9-tools-on.png') });
  });
});
