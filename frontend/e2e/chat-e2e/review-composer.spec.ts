import fs from 'node:fs';
import path from 'node:path';
import type { Page, Request } from '@playwright/test';
import { test, expect, login, gotoApp, composer, FULL_USER } from './helpers';

const SHOTS = `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/after/review-composer`;
const OBS = '/tmp/claude-1000/-home-ubuntu-Code-Huf/56c62cee-e12d-42a3-a074-90c1ef4c3d8e/scratchpad/rc-obs.jsonl';
const FILES = process.env.CHAT_E2E_FILES_DIR || `${process.cwd()}/../huf/testing/fixtures/files`;
const SA = '/chat/new?agent=E2E%20Streaming%20Agent';
const VA = '/chat/new?agent=RC%20Voice%20Stream';
const TA = '/chat/new?agent=E2E%20Tools%20Agent';
const obs = (id: string, data: unknown) => fs.appendFileSync(OBS, JSON.stringify({ id, data }) + '\n');
const shot = (p: Page, n: string) => p.screenshot({ path: path.join(SHOTS, `${n}.png`) });
const sendBtn = (p: Page) => p.getByRole('button', { name: 'Send message' });
const tog = (p: Page) => p.getByTestId('composer-tools-toggle');

function track(page: Page) {
  const reqs: { url: string; body: string }[] = [];
  page.on('request', (r: Request) => {
    const u = r.url();
    if (r.method() === 'POST' && (u.includes('/api/method/huf.ai') || u.includes('/huf/stream/') || u.includes('upload'))) {
      reqs.push({ url: u.replace(/^.*\/(api\/method|huf)\//, ''), body: (r.postData() || '').slice(0, 2500) });
    }
  });
  return reqs;
}
test.use({ launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] } });

test.describe('review composer', () => {
  test.beforeEach(async ({ page, context }) => {
    await context.grantPermissions(['microphone', 'clipboard-read', 'clipboard-write'], { origin: 'http://rcomp.localhost:8590' });
    await login(page, FULL_USER);
  });


  const RT = '/chat/new?agent=RC%20Tools%20Stream';
  const cidOf = (p: Page) => p.url().match(/\/chat\/([^/?#]+)/)?.[1];

  test('TOOLS-OFF: ui, new chat via SSE, persistence, request boundary', async ({ page }) => {
    await gotoApp(page, RT);
    const reqs = track(page);
    await expect(tog(page)).toBeVisible();
    const on0 = await tog(page).getAttribute('data-tools-enabled');
    await shot(page, 'T1-tools-on-default');
    await tog(page).click();
    await expect(page.getByTestId('composer-tools-off-chip')).toBeVisible();
    await shot(page, 'T2-tools-off-chip-new-chat');
    const box = composer(page);
    await box.fill('rc tools off [[scenario:tool_single]]');
    await sendBtn(page).click();
    await page.waitForURL(/\/chat\/(?!new)/, { timeout: 60000 });
    const cid = cidOf(page);
    await expect(page.getByText('I added the numbers').first()).toBeVisible({ timeout: 60000 });
    await page.waitForTimeout(1500);
    const toolRowsOff = await page.getByText('test_echo').count();
    await shot(page, 'T3-tools-off-run-no-tool-row');
    const stream = reqs.find((r) => r.url.startsWith('stream/'));
    const restCreate = reqs.filter((r) => r.url.includes('new_conversation'));
    const chipAfter = await page.getByTestId('composer-tools-off-chip').count();
    obs('tools-off-new', { on0, cid, streamBody: stream?.body, restCreate: restCreate.length, toolRowsOff, chipAfter, urls: reqs.map((r) => r.url) });
    await page.reload(); await page.waitForLoadState('networkidle');
    await page.waitForTimeout(1500);
    const afterReload = await tog(page).getAttribute('data-tools-enabled');
    await shot(page, 'T4-tools-off-persisted-reload');
    // new chat default is on again
    await gotoApp(page, RT);
    const newChatDefault = await tog(page).getAttribute('data-tools-enabled');
    // back to chat, flip on, send tool_single
    await gotoApp(page, `/chat/${cid}`);
    await page.waitForTimeout(1000);
    const reqs2 = track(page);
    await tog(page).click();
    await page.waitForTimeout(800);
    const nowOn = await tog(page).getAttribute('data-tools-enabled');
    await composer(page).fill('rc tools back on [[scenario:tool_single]]');
    await sendBtn(page).click();
    await page.getByText('test_echo').first().waitFor({ timeout: 45000 }).catch(() => {});
    await page.waitForTimeout(2500);
    await shot(page, 'T5-tools-on-again-tool-row');
    obs('tools-off-persist', { afterReload, newChatDefault, nowOn, toolRowsOn: await page.getByText('test_echo').count(), reqs2: reqs2.map((r) => r.url + ' ' + r.body.slice(0, 200)) });
    // toggling while a chat is open persists server side: toggle off again, reload
    await tog(page).click(); await page.waitForTimeout(800);
    await page.reload(); await page.waitForTimeout(2500);
    obs('tools-off-persist2', { afterOffReload: await tog(page).getAttribute('data-tools-enabled') });
  });

  test('U-01 width and U-07 pane controls', async ({ page }) => {
    await gotoApp(page, SA);
    await composer(page).fill('rc width [[scenario:artifact_multi]]');
    await sendBtn(page).click();
    await page.waitForURL(/\/chat\/(?!new)/, { timeout: 60000 });
    await expect(page.getByText('Here are four artifacts')).toBeVisible({ timeout: 60000 });
    await page.waitForTimeout(2500);
    const m = async () => page.evaluate(() => {
      const ta = document.querySelector('[data-chat-composer]') as HTMLElement;
      const form = ta.closest('form') as HTMLElement;
      const rect = (e: Element | null) => { const r = e?.getBoundingClientRect(); return r ? { l: Math.round(r.left), r: Math.round(r.right), w: Math.round(r.width) } : null; };
      const msg = Array.from(document.querySelectorAll('[data-role], article, .group')).map((e) => rect(e)).filter(Boolean).slice(0, 3);
      const root = form.parentElement as HTMLElement;
      const user = Array.from(document.querySelectorAll('div')).find((d) => d.textContent === 'rc width [[scenario:artifact_multi]]');
      return { form: rect(form), root: rect(root), msgs: msg, user: rect(user ?? null), vw: innerWidth };
    });
    const wide = await m();
    await shot(page, 'U01-composer-width-1440');
    await page.getByRole('button', { name: 'Show artifacts' }).click();
    await page.waitForTimeout(1500);
    const pane = await m();
    const ctr = {
      attach: await page.getByRole('button', { name: /attach/i }).count(),
      tools: await tog(page).count(),
      send: await sendBtn(page).count(),
      model: await page.locator('form').last().innerText(),
    };
    const ov = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    await shot(page, 'U07-pane-open-controls');
    await page.setViewportSize({ width: 1100, height: 800 }); await page.waitForTimeout(800);
    await shot(page, 'U07-pane-open-1100');
    const narrow = { tools: await tog(page).isVisible(), send: await sendBtn(page).isVisible(), attach: await page.getByRole('button', { name: /attach/i }).first().isVisible().catch(() => false) };
    obs('U01-U07', { wide, pane, ctr: { ...ctr, model: ctr.model.slice(0, 200) }, ov, narrow });
  });

  const mic = (p: Page) => p.locator('button[title^="Record audio"], button[aria-label="Voice input is off for this agent"]').first();
  const urlId = (p: Page) => p.url().match(/\/chat\/([^/?#]+)/)?.[1];

  test('B-06 stop first stream keeps conversation', async ({ page }) => {
    await gotoApp(page, SA);
    await composer(page).fill('rc b06 [[scenario:slow_stream]]');
    await sendBtn(page).click();
    await page.waitForTimeout(600);
    await page.getByRole('button', { name: /stop/i }).first().waitFor({ timeout: 15000 });
    await page.waitForTimeout(3000);
    await page.getByRole('button', { name: /stop/i }).first().click();
    await page.waitForTimeout(3000);
    const id = urlId(page);
    await shot(page, 'B06-after-stop');
    const body = await page.locator('main').innerText();
    obs('B-06', { url: page.url(), id, bodyHead: body.slice(0, 400), hasFailedCard: /Agent run failed/.test(body) });
    await page.reload(); await page.waitForTimeout(2500);
    obs('B-06-reload', { url: page.url(), body: (await page.locator('main').innerText()).slice(0, 300) });
    await shot(page, 'B06-after-reload');
  });

  test('B-07 streaming survives one error', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    await composer(page).fill('rc b07 [[scenario:error_401]]');
    await sendBtn(page).click();
    await page.waitForTimeout(4000);
    const url1 = page.url();
    await composer(page).fill('rc b07 follow up');
    await sendBtn(page).click();
    await page.waitForTimeout(6000);
    await shot(page, 'B07-followup');
    obs('B-07', { url1, url2: page.url(), reqs: reqs.map((r) => r.url + ' ' + r.body.slice(0, 120)) });
  });

  test('double-send lock and rapid Enter', async ({ page }) => {
    const out: unknown[] = [];
    for (let i = 0; i < 3; i++) {
      await gotoApp(page, SA);
      const reqs = track(page);
      await composer(page).fill(`rc dbl ${i}`);
      await sendBtn(page).dblclick({ delay: 5 });
      await page.waitForTimeout(5000);
      out.push({ i, url: page.url(), streams: reqs.filter((r) => r.url.startsWith('stream/')).length, users: await page.getByText(`rc dbl ${i}`, { exact: true }).count() });
    }
    await gotoApp(page, SA);
    const reqs = track(page);
    await composer(page).fill('rc enter x3');
    await composer(page).press('Enter'); await composer(page).press('Enter'); await composer(page).press('Enter');
    await page.waitForTimeout(5000);
    out.push({ enter3: reqs.filter((r) => r.url.startsWith('stream/')).length, url: page.url() });
    await shot(page, 'DBL-after-rapid-enter');
    obs('double-send', out);
  });

  test('V3-01 IME and V3-02 stop guard', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    const box = composer(page);
    await box.fill('にほん');
    await box.evaluate((el) => { el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })); });
    await box.evaluate((el) => { el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 229, bubbles: true, cancelable: true })); });
    await page.waitForTimeout(1500);
    const afterIme = reqs.length;
    const val = await box.inputValue();
    await shot(page, 'V301-ime-not-sent');
    await box.press('Enter');
    await page.waitForTimeout(1500);
    const afterEnter = reqs.filter((r) => r.url.startsWith('stream/')).length;
    obs('V3-01', { afterIme, val, afterEnter });
    // V3-02: click Send then immediately click the swapped control within grace
    await gotoApp(page, SA);
    const reqs2 = track(page);
    await composer(page).fill('rc stopguard [[scenario:slow_stream]]');
    const sb = await sendBtn(page).boundingBox();
    await page.mouse.click(sb!.x + sb!.width / 2, sb!.y + sb!.height / 2);
    await page.waitForTimeout(120);
    await page.mouse.click(sb!.x + sb!.width / 2, sb!.y + sb!.height / 2);
    await page.waitForTimeout(2500);
    const stillStreaming = await page.getByRole('button', { name: /stop/i }).count();
    await shot(page, 'V302-click-click-still-streaming');
    obs('V3-02', { url: page.url(), stopVisible: stillStreaming, streams: reqs2.filter((r) => r.url.startsWith('stream/')).length });
    // an intentional stop after grace works
    await page.getByRole('button', { name: /stop/i }).first().click();
    await page.waitForTimeout(2000);
    obs('V3-02b', { stopVisibleAfterStop: await page.getByRole('button', { name: /stop/i }).count() });
  });

  test('V3-04 accept list and rejection', async ({ page }) => {
    await gotoApp(page, SA);
    const accept = await page.locator('input[type=file]').first().getAttribute('accept');
    const multiple = await page.locator('input[type=file]').first().getAttribute('multiple');
    await page.locator('input[type=file]').first().setInputFiles(`${FILES}/e2e-notes.txt`);
    await page.waitForTimeout(1500);
    await shot(page, 'V304-txt-rejected');
    const toast = await page.locator('[data-sonner-toast]').allInnerTexts();
    const cards = await page.locator('form').last().innerText();
    obs('V3-04', { accept, multiple, toast, cardsText: cards.slice(0, 200) });
  });

  test('V3-07 mic disabled+tooltip, V3-10 denied toast', async ({ page, browser }) => {
    await gotoApp(page, SA);
    const b = mic(page);
    const wrapTitle = await b.evaluate((el) => (el.closest('span[title]') as HTMLElement | null)?.title ?? null);
    obs('V3-07-off', { disabled: await b.isDisabled(), label: await b.getAttribute('aria-label'), wrapTitle });
    await b.hover({ force: true }).catch(() => {});
    await page.mouse.move(0, 0);
    await page.locator('span[title^="Voice is off"]').hover();
    await page.waitForTimeout(1500);
    await shot(page, 'V307-mic-disabled-hover');
    await gotoApp(page, VA);
    obs('V3-07-on', { disabled: await mic(page).isDisabled(), title: await mic(page).getAttribute('title') });
    await shot(page, 'V307-mic-enabled-voice-on');
    // denied
    await page.addInitScript(() => { navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('denied', 'NotAllowedError')); });
    await gotoApp(page, VA);
    await mic(page).click();
    await page.waitForTimeout(1200);
    const t = await page.locator('[data-sonner-toast]').allInnerTexts();
    await shot(page, 'V310-mic-denied-toast');
    obs('V3-10', { toasts: t, micDisabledAfter: await mic(page).isDisabled() });
  });

  test('files: multi, drop, paste, request payload, retry, remove', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    const fi = page.locator('input[type=file]').first();
    await fi.setInputFiles([`${FILES}/e2e-image.png`, `${FILES}/e2e-image.png`]);
    await page.waitForTimeout(3000);
    await shot(page, 'F1-two-files-picker');
    // paste image
    await composer(page).evaluate(async (el) => {
      const bin = atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==');
      const arr = Uint8Array.from(bin, (c) => c.charCodeAt(0));
      const f = new File([arr], 'pasted.png', { type: 'image/png' });
      const dt = new DataTransfer(); dt.items.add(f);
      el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
    });
    await page.waitForTimeout(2500);
    // drop
    await page.locator('form').last().evaluate((el) => {
      const arr = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='), (c) => c.charCodeAt(0));
      const dt = new DataTransfer(); dt.items.add(new File([arr], 'dropped.png', { type: 'image/png' }));
      el.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
      el.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
    });
    await page.waitForTimeout(2500);
    await shot(page, 'F2-after-paste-and-drop');
    const names = await page.locator('form').last().innerText();
    await composer(page).fill('rc files please');
    await sendBtn(page).click();
    await page.waitForURL(/\/chat\/(?!new)/, { timeout: 60000 }).catch(() => {});
    await page.waitForTimeout(6000);
    await shot(page, 'F3-sent-multi');
    const st = reqs.find((r) => r.url.startsWith('stream/'));
    obs('files-multi', { cardsText: names.slice(0, 300), uploads: reqs.filter((r) => r.url.includes('upload_file')).length, streamBodyHead: st?.body, url: page.url(), cid: urlId(page) });
  });

  test('upload retry and remove; limit of 5', async ({ page }) => {
    await gotoApp(page, SA);
    let fail = true;
    await page.route('**/api/method/huf.ai.agent.chat.upload_file_attachment_web', (r) => (fail ? r.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ exc_type: 'ValidationError', _server_messages: JSON.stringify([JSON.stringify({ message: 'rc forced failure' })]) }) }) : r.continue()));
    await page.locator('input[type=file]').first().setInputFiles(`${FILES}/e2e-image.png`);
    await page.waitForTimeout(2500);
    await shot(page, 'F4-upload-failed-retry');
    const retry = page.getByRole('button', { name: 'Retry upload' });
    const hasRetry = await retry.count();
    fail = false;
    if (hasRetry) await retry.click();
    await page.waitForTimeout(3000);
    await shot(page, 'F5-after-retry');
    const afterRetryRemove = await page.getByRole('button', { name: /remove/i }).count();
    await page.getByRole('button', { name: /remove/i }).first().click().catch(() => {});
    await page.waitForTimeout(800);
    const afterRemove = await page.getByRole('button', { name: /remove/i }).count();
    // limit
    await page.locator('input[type=file]').first().setInputFiles(Array(7).fill(`${FILES}/e2e-image.png`));
    await page.waitForTimeout(3500);
    await shot(page, 'F6-limit-5');
    obs('retry-remove', { hasRetry, afterRetryRemove, afterRemove, toasts: await page.locator('[data-sonner-toast]').allInnerTexts(), cards: await page.getByRole('button', { name: /remove/i }).count() });
  });

  test('Esc stop, ArrowUp recall, slash shortcut', async ({ page }) => {
    const stopBtn = () => page.getByRole('button', { name: /stop/i });
    await gotoApp(page, SA);
    await composer(page).fill('rc esc one [[scenario:slow_stream]]');
    await sendBtn(page).click();
    await stopBtn().first().waitFor({ timeout: 15000 });
    await page.waitForTimeout(2500);
    const before = await stopBtn().count();
    await page.keyboard.press('Escape'); // focus: composer? (textarea disabled/blurred) -> body
    await page.waitForTimeout(2500);
    const after = await stopBtn().count();
    await shot(page, 'ESC-stop-new-chat');
    const main1 = await page.locator('main').last().innerText();
    obs('Esc-new', { before, after, url: page.url(), main: main1.slice(0, 500) });
    // second: existing chat, focus composer, Esc
    await page.waitForTimeout(1500);
    await composer(page).fill('rc esc two [[scenario:slow_stream]]');
    await sendBtn(page).click();
    await stopBtn().first().waitFor({ timeout: 15000 });
    await page.waitForTimeout(2000);
    await composer(page).focus();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(2500);
    obs('Esc-existing', { after: await stopBtn().count(), url: page.url() });
    await shot(page, 'ESC-stop-existing-composer-focus');
    // esc with no run does nothing
    await page.keyboard.press('Escape');
    await composer(page).fill('');
    await composer(page).focus();
    await page.keyboard.press('ArrowUp');
    obs('ArrowUp', { val: await composer(page).inputValue() });
    await shot(page, 'UP-recall');
    await page.keyboard.press('Enter'); await page.waitForTimeout(500);
    obs('ArrowUp-enter-sent-again', {});
    await composer(page).fill('typed'); await composer(page).press('ArrowUp');
    obs('ArrowUp-nonempty', { val: await composer(page).inputValue() });
    await composer(page).fill('');
    await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
    await page.keyboard.press('/');
    await page.waitForTimeout(300);
    obs('slash', { focused: await page.evaluate(() => document.activeElement?.hasAttribute('data-chat-composer')), val: await composer(page).inputValue(), attr: await page.locator('textarea[data-chat-composer]').count() });
  });

  test('drafts per conversation', async ({ page }) => {
    await gotoApp(page, SA);
    await composer(page).fill('draft-new-SA');
    await gotoApp(page, '/chat/new?agent=E2E%20Assistant');
    const other = await composer(page).inputValue();
    await composer(page).fill('draft-new-EA');
    await gotoApp(page, SA);
    const backSA = await composer(page).inputValue();
    // existing chats
    await composer(page).fill('');
    await composer(page).fill('rc draft seed A');
    await sendBtn(page).click();
    await page.waitForURL(/\/chat\/(?!new)/, { timeout: 30000 });
    const a = urlId(page);
    await page.waitForTimeout(4000);
    await composer(page).fill('draft-for-A');
    await gotoApp(page, SA);
    await composer(page).fill('rc draft seed B');
    await sendBtn(page).click();
    await page.waitForURL(/\/chat\/(?!new)/, { timeout: 30000 });
    await page.waitForTimeout(4000);
    const bBefore = await composer(page).inputValue();
    await gotoApp(page, `/chat/${a}`);
    await page.waitForTimeout(1500);
    const aBack = await composer(page).inputValue();
    await shot(page, 'DRAFT-A-restored');
    await sendBtn(page).click();
    await page.waitForTimeout(4000);
    await page.reload(); await page.waitForTimeout(1500);
    obs('drafts', { other, backSA, bBefore, aBack, afterSendReload: await composer(page).inputValue() });
  });

  test('V3-12 retry recording, U-24, U-09', async ({ page }) => {
    await gotoApp(page, VA);
    const reqs = track(page);
    let fail = true;
    await page.route('**/api/method/huf.ai.agent.chat.upload_audio_and_transcribe_web', (r) => (fail ? r.abort() : r.continue()));
    await mic(page).click();
    await page.waitForTimeout(2500);
    await shot(page, 'V312-recording');
    await page.locator('button[title^="Record audio"]').click().catch(async () => { await page.locator('form button').filter({ has: page.locator('svg.lucide-square') }).click(); });
    await page.waitForTimeout(4000);
    await shot(page, 'V312-failed-banner');
    const banner = await page.getByRole('button', { name: 'Retry', exact: true }).count();
    const toasts = await page.locator('[data-sonner-toast]').allInnerTexts();
    fail = false;
    if (banner) await page.getByRole('button', { name: 'Retry', exact: true }).click();
    await page.waitForTimeout(7000);
    await shot(page, 'V312-after-retry');
    obs('V3-12', { banner, toasts, url: page.url(), body: (await page.locator('main').innerText()).slice(0, 300), reqs: reqs.map((r) => r.url) });
    // U-24 / U-09
    const formText = await page.locator('form').last().innerText();
    const sizes = await page.evaluate(() => {
      const f = document.querySelector('[data-chat-composer]')!.closest('form')!;
      const set = new Set<string>();
      f.querySelectorAll('*').forEach((e) => set.add(getComputedStyle(e).fontSize));
      return Array.from(set);
    });
    obs('U-24-U-09', { formText, sizes, modelInHeader: await page.getByText('gpt-5.4-mini').count() });
  });
  test('B-08 voice note in new chat then follow-up; B-06 text', async ({ page }) => {
    await gotoApp(page, VA);
    await mic(page).click(); await page.waitForTimeout(2500);
    await page.locator('button[title^="Record audio"]').click();
    await page.waitForURL(/\/chat\/(?!new)/, { timeout: 60000 });
    await page.waitForTimeout(6000);
    await shot(page, 'B08-after-voice');
    const m1 = (await page.locator('main').last().innerText());
    await composer(page).fill('rc b08 follow-up');
    await sendBtn(page).click();
    await page.waitForTimeout(6000);
    const m2 = (await page.locator('main').last().innerText());
    await shot(page, 'B08-after-followup');
    const cid = urlId(page);
    obs('B-08', { cid, tail1: m1.slice(-250), tail2: m2.slice(-300), followCount: (m2.match(/rc b08 follow-up/g) || []).length });
    await page.reload(); await page.waitForTimeout(2500);
    obs('B-08-reload', { tail: (await page.locator('main').last().innerText()).slice(-300) });
    // B-06 transcript
    await gotoApp(page, SA);
    await composer(page).fill('rc b06b [[scenario:slow_stream]]');
    await sendBtn(page).click();
    await page.getByRole('button', { name: /stop/i }).first().waitFor({ timeout: 15000 });
    await page.waitForTimeout(3000);
    await page.getByRole('button', { name: /stop/i }).first().click();
    await page.waitForTimeout(3000);
    obs('B-06b', { url: page.url(), msgs: await page.locator('[data-chat-area], main').last().evaluate((m) => (m as HTMLElement).innerText.slice(-600)) });
    await shot(page, 'B06-stopped-partial-kept');
  });

  test('drop onto dropzone', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    const dz = page.getByTestId('composer-dropzone');
    await dz.evaluate((el) => {
      const arr = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='), (c) => c.charCodeAt(0));
      const dt = new DataTransfer(); dt.items.add(new File([arr], 'dropped.png', { type: 'image/png' }));
      (window as any).__dt = dt;
      el.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
    });
    await page.waitForTimeout(300);
    await shot(page, 'F7-drag-active');
    await dz.evaluate((el) => { el.dispatchEvent(new DragEvent('drop', { dataTransfer: (window as any).__dt, bubbles: true, cancelable: true })); });
    await page.waitForTimeout(2500);
    await shot(page, 'F8-dropped');
    const txt = await page.locator('form').last().innerText();
    await composer(page).fill('rc drop send'); await sendBtn(page).click();
    await page.waitForTimeout(5000);
    const st = reqs.find((r) => r.url.startsWith('stream/'));
    obs('drop', { txt, streamBody: st?.body.slice(0, 400) });
  });

  test('probe', async ({ page }) => {
    await gotoApp(page, SA);
    await shot(page, '00-probe');
    obs('probe', { toggle: await tog(page).count(), html: (await page.locator('form').last().innerHTML()).slice(0, 3000) });
  });
});
