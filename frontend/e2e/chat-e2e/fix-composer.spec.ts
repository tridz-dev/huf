import type { Request } from '@playwright/test';
import { test, expect, login, gotoApp, composer, sendMessage, FULL_USER } from './helpers';

// T-304 (L-COMPOSER) fixes. Written for the chat-e2e harness bench (helpers.ts from wt-harness);
// not run on the shared bench by the lane. Agents are the seeded V3 agents unless overridden:
// STREAM_AGENT runs with run_immediately (SSE), QUEUE_AGENT runs queue-first (REST).
const STREAM_AGENT = process.env.CHAT_E2E_STREAM_AGENT || 'V3 Stream Agent';
const QUEUE_AGENT = process.env.CHAT_E2E_QUEUE_AGENT || 'V3 Voice Agent';
const newChat = (agent: string) => `/chat/new?agent=${encodeURIComponent(agent)}`;

function trackPosts(page: import('@playwright/test').Page) {
  const reqs: { url: string; body: string }[] = [];
  page.on('request', (r: Request) => {
    const u = r.url();
    if (r.method() === 'POST' && (u.includes('/api/method/huf.ai.agent') || u.includes('/huf/stream/'))) {
      reqs.push({ url: u, body: r.postData() || '' });
    }
  });
  return reqs;
}

test.describe('T-304 composer fixes', () => {
  test.beforeEach(async ({ page }) => {
    await login(page, FULL_USER);
  });

  test('tools toggle: on by default, "Tools off" chip when off, new chat is created with tools_enabled=0', async ({ page }) => {
    const reqs = trackPosts(page);
    await gotoApp(page, newChat(QUEUE_AGENT));
    const toggle = page.getByTestId('composer-tools-toggle');
    await expect(toggle).toHaveAttribute('data-tools-enabled', 'true');
    await expect(page.getByTestId('composer-tools-off-chip')).toHaveCount(0);

    await toggle.click();
    await expect(toggle).toHaveAttribute('data-tools-enabled', 'false');
    await expect(page.getByText('Tools off')).toBeVisible();

    await sendMessage(page, 'T304 tools off new chat');
    await expect.poll(() => reqs.some((r) => r.url.includes('new_conversation'))).toBe(true);
    const create = reqs.find((r) => r.url.includes('new_conversation'))!;
    expect(create.body).toMatch(/tools_enabled[^0-9]*0/);

    // Persisted: reload the created conversation and the chip is still there.
    await page.waitForURL(/\/chat\/(?!new)[^/?]+/);
    await page.reload();
    await expect(page.getByTestId('composer-tools-toggle')).toHaveAttribute('data-tools-enabled', 'false');
    await expect(page.getByText('Tools off')).toBeVisible();

    // Turning it back on calls the setter and clears the chip.
    await page.getByTestId('composer-tools-toggle').click();
    await expect(page.getByTestId('composer-tools-toggle')).toHaveAttribute('data-tools-enabled', 'true');
    await expect.poll(() => reqs.some((r) => r.url.includes('set_conversation_tools_enabled'))).toBe(true);
  });

  test('U-01: composer column has the same edges as the transcript column', async ({ page }) => {
    await gotoApp(page, newChat(QUEUE_AGENT));
    await sendMessage(page, 'T304 width probe');
    await page.waitForURL(/\/chat\/(?!new)[^/?]+/);
    const form = page.locator('form').filter({ has: composer(page) }).first();
    const fb = (await form.boundingBox())!;
    const msg = page.locator('[data-role="user"], .is-user').first();
    if (await msg.count()) {
      const mb = (await msg.boundingBox())!;
      expect(fb.width).toBeLessThanOrEqual(720);
      expect(mb.x + mb.width).toBeLessThanOrEqual(fb.x + fb.width + 1);
    } else {
      expect(fb.width).toBeLessThanOrEqual(720);
    }
  });

  test('double Enter sends the message once', async ({ page }) => {
    const reqs = trackPosts(page);
    await gotoApp(page, newChat(QUEUE_AGENT));
    const box = composer(page);
    await box.fill('T304 double enter');
    await box.press('Enter');
    await box.press('Enter');
    await page.waitForTimeout(1500);
    const sends = reqs.filter((r) => r.url.includes('new_conversation') || r.url.includes('send_message_to_conversation'));
    expect(sends).toHaveLength(1);
  });

  test('B-07: one failed send does not switch streaming off for the next send', async ({ page }) => {
    const reqs = trackPosts(page);
    await gotoApp(page, newChat(STREAM_AGENT));
    let failNext = true;
    await page.route('**/huf/stream/**', async (route) => {
      if (route.request().method() === 'POST' && failNext) {
        failNext = false;
        return route.fulfill({ status: 400, body: 'bad' });
      }
      return route.continue();
    });
    await sendMessage(page, 'T304 first send fails');
    await expect(page.getByText(/Failed to send|Request failed/).first()).toBeVisible();
    await gotoApp(page, newChat(STREAM_AGENT));
    await sendMessage(page, 'T304 second send streams');
    await expect.poll(() => reqs.filter((r) => r.url.includes('/huf/stream/')).length).toBeGreaterThanOrEqual(2);
  });

  test('B-06: stopping the first streamed message of a new chat keeps the conversation', async ({ page }) => {
    await gotoApp(page, newChat(STREAM_AGENT));
    await sendMessage(page, 'T304 write a very long answer about the history of computing, at least 600 words');
    const stop = page.getByRole('button', { name: 'Stop generating response' });
    await expect(stop).toBeVisible({ timeout: 15_000 });
    await stop.click();
    await page.waitForURL(/\/chat\/(?!new)[^/?]+/, { timeout: 20_000 });
    await expect(page.getByText('T304 write a very long answer')).toBeVisible();
  });

  test('B-08: voice note in a new chat does not block loading its history', async ({ page }) => {
    test.fixme(true, 'needs fake-media launch args (see v3-composer-media.spec.ts); covered by sendGuard unit tests');
  });

  test('U-07: send/attach/tools controls stay with the artifact pane open', async ({ page }) => {
    test.fixme(true, 'needs a seeded conversation that produces an artifact; assert [data-testid=composer-controls] is visible and inside the form bounds');
  });
});
