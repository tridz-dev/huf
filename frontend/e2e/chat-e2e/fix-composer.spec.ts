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

  // T-308 (V3 follow-ups). Not run on the shared bench by the lane.
  test('V3-01: Enter during IME composition does not send', async ({ page }) => {
    const reqs = trackPosts(page);
    await gotoApp(page, newChat(QUEUE_AGENT));
    const box = composer(page);
    await box.fill('にほん');
    await box.evaluate((el) => el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })));
    await page.waitForTimeout(500);
    expect(reqs.some((r) => r.url.includes('new_conversation'))).toBe(false);
    await expect(box).toHaveValue('にほん');
  });

  test('V3-02: double-clicking Send does not stop the run it just started', async ({ page }) => {
    await gotoApp(page, newChat(STREAM_AGENT));
    await composer(page).fill('T308 double click');
    await page.getByRole('button', { name: 'Send message' }).dblclick();
    await page.waitForURL(/\/chat\/(?!new)[^/?]+/, { timeout: 20_000 });
    await expect(page.getByText('T308 double click')).toBeVisible();
  });

  test('V3-05: several files by picker, drop and paste stage as separate cards', async ({ page }) => {
    await gotoApp(page, newChat(STREAM_AGENT));
    const png = { name: 'a.png', mimeType: 'image/png', buffer: Buffer.from('iVBORw0KGgo=', 'base64') };
    await page.locator('input[type=file]').setInputFiles([png, { ...png, name: 'b.png' }]);
    await expect(page.getByTestId('pending-files').getByText(/\.png/)).toHaveCount(2);

    // Drop and paste go through the same path; synthesise the events with a DataTransfer.
    await page.getByTestId('composer-dropzone').evaluate((el) => {
      const dt = new DataTransfer();
      dt.items.add(new File([new Uint8Array([1])], 'dropped.png', { type: 'image/png' }));
      el.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
    });
    await expect(page.getByText('dropped.png')).toBeVisible();
    await composer(page).evaluate((el) => {
      const dt = new DataTransfer();
      dt.items.add(new File([new Uint8Array([2])], 'image.png', { type: 'image/png' }));
      el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
    });
    await expect(page.getByText(/pasted-image-/)).toBeVisible();
    // Remove works on any card.
    await page.getByRole('button', { name: 'Remove attachment' }).first().click();
    await expect(page.getByTestId('pending-files').getByRole('button', { name: 'Remove attachment' })).toHaveCount(3);
  });

  test('V3-07: a text-only agent shows a disabled mic that says how to turn voice on', async ({ page }) => {
    await gotoApp(page, newChat('E2E Assistant')); // seeded with voice_enabled=0
    const mic = page.getByLabel('Voice input is off for this agent');
    await expect(mic).toBeDisabled();
    await expect(page.locator('span[title*="Voice calls"]')).toBeVisible();
  });

  test('V3-10: a blocked microphone shows a toast with how to allow it', async ({ page }) => {
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('denied', 'NotAllowedError'));
    });
    await gotoApp(page, newChat(QUEUE_AGENT)); // voice_enabled=1
    await page.getByTitle(/Record audio and transcribe/).click();
    await expect(page.getByText(/Microphone access is blocked/)).toBeVisible();
  });

  test('T-313: Esc stops, ArrowUp recalls the last message, composer is marked, tools-off new chat streams', async ({ page }) => {
    const reqs = trackPosts(page);
    await gotoApp(page, newChat(STREAM_AGENT));
    await expect(page.locator('textarea[data-chat-composer]')).toHaveCount(1);
    await page.getByTestId('composer-tools-toggle').click();
    await sendMessage(page, 'T313 write a very long answer about the history of computing, at least 600 words');
    await expect.poll(() => reqs.some((r) => r.url.includes('/huf/stream/'))).toBe(true);
    expect(reqs.find((r) => r.url.includes('/huf/stream/'))!.body).toMatch(/"tools_enabled":\s*0/);
    expect(reqs.some((r) => r.url.includes('new_conversation'))).toBe(false);
    await expect(page.getByRole('button', { name: 'Stop generating response' })).toBeVisible({ timeout: 15_000 });
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', { name: 'Stop generating response' })).toHaveCount(0, { timeout: 15_000 });
    await composer(page).focus();
    await page.keyboard.press('ArrowUp');
    await expect(composer(page)).toHaveValue(/T313 write a very long answer/);
  });

  test('V1-11: an unsent draft survives switching agent and back, and is cleared on send', async ({ page }) => {
    await gotoApp(page, newChat(QUEUE_AGENT));
    await composer(page).fill('T316 draft for queue agent');
    await gotoApp(page, newChat(STREAM_AGENT));
    await expect(composer(page)).toHaveValue('');
    await composer(page).fill('T316 draft for stream agent');
    await gotoApp(page, newChat(QUEUE_AGENT));
    await expect(composer(page)).toHaveValue('T316 draft for queue agent');
    await sendMessage(page, 'T316 draft for queue agent');
    await gotoApp(page, newChat(QUEUE_AGENT));
    await expect(composer(page)).toHaveValue('');
  });

  test('V3-12: a failed transcription keeps the recording with Retry and Discard', async ({ page }) => {
    await page.addInitScript(() => {
      // Tiny silent stream so the recorder has something to record without a real microphone.
      navigator.mediaDevices.getUserMedia = async () => {
        const ctx = new AudioContext();
        return ctx.createMediaStreamDestination().stream;
      };
    });
    let calls = 0;
    await page.route('**/upload_audio_and_transcribe_web**', (route) => {
      calls += 1;
      return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ exc_type: 'ValidationError', _server_messages: '[]' }) });
    });
    await gotoApp(page, newChat(QUEUE_AGENT)); // voice_enabled=1
    await page.getByTitle(/Record audio and transcribe/).click();
    await page.waitForTimeout(800);
    await page.getByTitle(/Stop recording|Record audio and transcribe/).first().click();
    const banner = page.getByTestId('failed-recording-banner');
    await expect(banner).toBeVisible({ timeout: 15_000 });
    await banner.getByRole('button', { name: 'Retry' }).click();
    await expect.poll(() => calls).toBeGreaterThanOrEqual(2);
    await expect(banner).toBeVisible();
    await banner.getByRole('button', { name: 'Discard' }).click();
    await expect(banner).toHaveCount(0);
  });

  test('U-24: the model is named once (header), not again in the composer', async ({ page }) => {
    await gotoApp(page, newChat(STREAM_AGENT));
    const form = page.locator('form').filter({ has: composer(page) }).first();
    await expect(form.locator('[title]').filter({ hasText: /gpt|claude|gemini|mock/i })).toHaveCount(0);
    await expect(page.locator('header .font-mono, [data-chat-header] .font-mono').first()).toBeVisible();
  });

  test('U-09: composer text sizes come from tokens (13px input, 11px footnote)', async ({ page }) => {
    await gotoApp(page, newChat(STREAM_AGENT));
    await expect(composer(page)).toHaveCSS('font-size', '13px');
    await expect(page.getByText('AI output can be inaccurate.')).toHaveCSS('font-size', '11px');
  });
});
