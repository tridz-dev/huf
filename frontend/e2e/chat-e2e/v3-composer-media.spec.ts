import fs from 'node:fs';
import path from 'node:path';
import type { Page, Request } from '@playwright/test';
import { test, expect, login, gotoApp, composer, FULL_USER } from './helpers';

// V3 verification lane: composer (T-105) + audio/attachments/image paste (T-106).
// Own data only: agents "V3 Voice Agent" (queue), "V3 Stream Agent" (SSE), "V3 NoUpload Agent".
const SHOTS = `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/before/inapp/v3`;
const OBS = '/tmp/claude-1000/-home-ubuntu-Code-Huf/56c62cee-e12d-42a3-a074-90c1ef4c3d8e/scratchpad/v3-obs.jsonl';
const FILES = process.env.CHAT_E2E_FILES_DIR || `${process.cwd()}/../huf/testing/fixtures/files`;
const VA = '/chat/new?agent=V3%20Voice%20Agent';
const SA = '/chat/new?agent=V3%20Stream%20Agent';

function obs(id: string, data: unknown) {
  fs.appendFileSync(OBS, JSON.stringify({ id, data }) + '\n');
}
async function shot(page: Page, name: string) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
}
const sendBtn = (p: Page) => p.getByRole('button', { name: 'Send message' });

function track(page: Page) {
  const reqs: { method: string; url: string; body: string }[] = [];
  page.on('request', (r: Request) => {
    const u = r.url();
    if (r.method() === 'POST' && (u.includes('/api/method/huf.ai.agent') || u.includes('/huf/stream/'))) {
      const pd = r.postData() || '';
      reqs.push({ method: r.method(), url: u.replace(/^.*\/(api\/method|huf)\//, ''), body: pd.length > 1500 ? pd.slice(0, 1500) + `...(${pd.length})` : pd });
    }
  });
  return reqs;
}

test.use({ launchOptions: { args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'] } });

test.describe('V3 composer', () => {
  test.beforeEach(async ({ page, context }) => {
    await context.grantPermissions(['microphone', 'clipboard-read', 'clipboard-write'], { origin: (process.env.PW_BASE_URL || 'http://harness.localhost:8590') });
    await login(page, FULL_USER);
  });

  test('focus on load, typing, multiline, growth, max height', async ({ page }) => {
    await gotoApp(page, VA);
    const box = composer(page);
    await expect(box).toBeVisible();
    const focused = await page.evaluate(() => document.activeElement?.tagName);
    const send0 = await sendBtn(page).isDisabled();
    const h0 = (await box.boundingBox())!.height;
    await box.click();
    await page.keyboard.type('V3 line one');
    await page.keyboard.press('Shift+Enter');
    await page.keyboard.type('V3 line two');
    const val = await box.inputValue();
    const sendEnabled = !(await sendBtn(page).isDisabled());
    const lines = Array.from({ length: 4 }, (_, i) => `l${i}`).join('\n');
    await box.fill(lines);
    const h4 = (await box.boundingBox())!.height;
    await box.fill(Array.from({ length: 40 }, (_, i) => `row ${i}`).join('\n'));
    await page.waitForTimeout(300);
    const h40 = (await box.boundingBox())!.height;
    const ov = await box.evaluate((e) => getComputedStyle(e).overflowY);
    await shot(page, 'c01-composer-grown-light-1440');
    // 20k chars
    await box.fill('x'.repeat(20000));
    await page.waitForTimeout(300);
    const hLong = (await box.boundingBox())!.height;
    const pageScroll = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
    obs('composer-basic', { focused, send0, h0, val, sendEnabled, h4, h40, ov, hLong, pageScroll, requestsOnTypeEnter: 'see composer-enter' });
    expect(val).toBe('V3 line one\nV3 line two');
  });

  test('whitespace-only keeps send disabled; Enter on whitespace sends nothing', async ({ page }) => {
    await gotoApp(page, VA);
    const reqs = track(page);
    const box = composer(page);
    await box.fill('   \n  ');
    const dis = await sendBtn(page).isDisabled();
    await box.press('Enter');
    await page.waitForTimeout(800);
    obs('whitespace', { sendDisabled: dis, reqs: reqs.length, val: JSON.stringify(await box.inputValue()) });
    expect(dis).toBe(true);
    expect(reqs.length).toBe(0);
  });

  test('Enter sends, Shift+Enter does not, focus after send, textarea state during run', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    const box = composer(page);
    const tag = `V3 enter ${Date.now()}`;
    await box.fill(`${tag}\nsecond line`);
    await box.press('Shift+Enter');
    await page.waitForTimeout(400);
    const afterShift = reqs.length;
    await box.press('Enter');
    await page.waitForTimeout(150);
    const dis = await box.isDisabled();
    const clearedMid = await box.inputValue();
    await shot(page, 'c02-sending-state-light-1440');
    await expect(page.getByText(tag).nth(1)).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(1500);
    const focusAfter = await page.evaluate(() => document.activeElement?.tagName);
    const val = await box.inputValue();
    const userBubbles = await page.getByText(tag).count();
    obs('enter-send', { afterShift, textareaDisabledWhileSending: dis, clearedMid, focusAfter, valAfter: val, bubbles: userBubbles, reqs: reqs.map((r) => r.url), url: page.url() });
    await shot(page, 'c03-after-send-light-1440');
    expect(afterShift).toBe(0);
  });

  test('IME composition Enter must not submit', async ({ page }) => {
    await gotoApp(page, VA);
    const reqs = track(page);
    const box = composer(page);
    await box.fill('にほん');
    await box.evaluate((el) => {
      el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', isComposing: true, keyCode: 229, bubbles: true, cancelable: true }));
    });
    await page.waitForTimeout(1500);
    const sent = reqs.some((r) => /new_conversation|send_message|stream/.test(r.url));
    obs('ime', { submittedDuringComposition: sent, reqs: reqs.map((r) => r.url), valAfter: await box.inputValue() });
    expect(sent, 'Enter while isComposing submitted the message').toBe(false);
  });

  test('rapid Enter x3 and double-click: duplicates / loss (queue agent)', async ({ page }) => {
    await gotoApp(page, VA);
    const reqs = track(page);
    const box = composer(page);
    const tag = `V3 rapid ${Date.now()}`;
    await box.fill(tag);
    await box.press('Enter');
    await page.keyboard.press('Enter');
    await page.keyboard.press('Enter');
    await page.waitForTimeout(6000);
    const n = reqs.filter((r) => /new_conversation|send_message|stream/.test(r.url)).length;
    const bubbles = await page.getByText(tag, { exact: false }).count();
    await page.reload();
    await page.waitForLoadState('networkidle').catch(() => {});
    const after = await page.getByText(tag, { exact: false }).count();
    obs('rapid-enter-queue', { sendRequests: n, bubblesLive: bubbles, bubblesAfterReload: after, reqs: reqs.map((r) => r.url), url: page.url() });
    expect(n).toBe(1);
  });

  test('double-click Send (stream agent)', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    const box = composer(page);
    const tag = `V3 dbl ${Date.now()}`;
    await box.fill(tag);
    await sendBtn(page).dblclick({ delay: 10 }).catch(() => {});
    await page.waitForTimeout(8000);
    const n = reqs.filter((r) => /new_conversation|send_message|stream/.test(r.url)).length;
    await page.reload();
    await page.waitForLoadState('networkidle').catch(() => {});
    const after = await page.getByText(tag, { exact: false }).count();
    obs('dblclick-stream', { sendRequests: n, bubblesAfterReload: after, reqs: reqs.map((r) => r.url), url: page.url() });
    expect(n).toBe(1);
  });

  test('rapid Enter x3 (stream agent)', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    const box = composer(page);
    const tag = `V3 rapidS ${Date.now()}`;
    await box.fill(tag);
    await box.press('Enter');
    await page.keyboard.press('Enter');
    await page.keyboard.press('Enter');
    await page.waitForTimeout(8000);
    const n = reqs.filter((r) => /new_conversation|send_message|stream/.test(r.url)).length;
    await page.reload();
    await page.waitForLoadState('networkidle').catch(() => {});
    const after = await page.getByText(tag, { exact: false }).count();
    obs('rapid-enter-stream', { sendRequests: n, bubblesAfterReload: after, reqs: reqs.map((r) => r.url), url: page.url() });
    expect(n).toBe(1);
  });

  test('paste text (multiline) via real clipboard', async ({ page }) => {
    await gotoApp(page, VA);
    const box = composer(page);
    await page.evaluate(() => navigator.clipboard.writeText('pasted A\npasted B\n\tindent C'));
    await box.click();
    await page.keyboard.press('Control+V');
    const v = await box.inputValue();
    const h = (await box.boundingBox())!.height;
    obs('paste-text', { value: v, height: h });
    expect(v).toBe('pasted A\npasted B\n\tindent C');
  });

  test('slash / mention commands in composer', async ({ page }) => {
    await gotoApp(page, VA);
    const box = composer(page);
    await box.click();
    await page.keyboard.type('/');
    await page.waitForTimeout(500);
    const slashPopup = await page.locator('[role="listbox"], [role="menu"], [cmdk-root]').count();
    await box.fill('');
    await page.keyboard.type('@');
    await page.waitForTimeout(500);
    const atPopup = await page.locator('[role="listbox"], [role="menu"], [cmdk-root]').count();
    await shot(page, 'c04-slash-at-light-1440');
    await gotoApp(page, '/');
    const hub = page.locator('textarea').last();
    await hub.click();
    await page.keyboard.type('/');
    await page.waitForTimeout(600);
    const hubPopup = await page.locator('[role="listbox"], [role="menu"], [cmdk-root]').count();
    await shot(page, 'c05-hub-slash-light-1440');
    obs('slash-mention', { chatSlashPopup: slashPopup, chatAtPopup: atPopup, hubSlashPopup: hubPopup });
  });

  test('draft persistence: switch chat, switch agent, new chat, reload', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    const box = composer(page);
    await box.fill('V3 DRAFT keep me');
    const spa = async (to: string) => {
      await page.evaluate((u) => { history.pushState({}, '', u); window.dispatchEvent(new PopStateEvent('popstate')); }, to);
      await page.waitForTimeout(1500);
    };
    await spa('/huf/chat/e2e-conv-rich');
    const inOtherChat = await composer(page).inputValue();
    await spa('/huf/chat/new?agent=E2E%20Tools%20Agent');
    const inNewAgent = await composer(page).inputValue();
    await spa('/huf/chat/e2e-conv-populated');
    await composer(page).fill('V3 DRAFT keep me');
    await page.reload();
    await page.waitForLoadState('networkidle').catch(() => {});
    const afterReload = await composer(page).inputValue();
    obs('draft', { carriedToOtherChat: inOtherChat, carriedToNewAgentChat: inNewAgent, afterReload });
    await shot(page, 'c06-draft-after-reload-light-1440');
  });

  test('draft sent into a different chat (leak)', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    await composer(page).fill('V3 leak draft ' + Date.now());
    await page.evaluate(() => { history.pushState({}, '', '/huf/chat/e2e-conv-rich'); window.dispatchEvent(new PopStateEvent('popstate')); });
    await page.waitForTimeout(1500);
    obs('draft-leak-ui', { headerUrl: page.url(), textareaValue: await composer(page).inputValue() });
  });

  test('agent switch via header: focus and composer state', async ({ page }) => {
    await gotoApp(page, VA);
    const box = composer(page);
    await box.fill('V3 agent switch draft');
    const trig = page.getByRole('button', { name: /V3 Voice Agent/ }).first();
    const has = await trig.count();
    if (has) { await trig.click(); await page.waitForTimeout(500); await shot(page, 'c07-agent-menu-light-1440'); }
    const opt = page.getByRole('menuitem', { name: /E2E Assistant/ }).first();
    let switched = false;
    if (await opt.count()) { await opt.click(); switched = true; await page.waitForTimeout(1500); }
    obs('agent-switch', { headerTriggerFound: !!has, switched, url: page.url(), valueAfter: await composer(page).inputValue(), focus: await page.evaluate(() => document.activeElement?.tagName) });
  });
});


const API = '/api/method/';
async function convMessages(page: Page, conv: string) {
  const r = await page.request.get('/api/resource/Agent Message', { params: { fields: JSON.stringify(['*']), filters: JSON.stringify([['conversation', '=', conv]]), order_by: 'creation asc', limit: '20' } });
  const j = await r.json();
  return Array.isArray(j.data) ? j.data : [{ role: 'ERR', content: JSON.stringify(j).slice(0, 300) }];
}
const fileInput = (p: Page) => p.locator('input[type=file]').first();
const urlConv = (p: Page) => p.url().split('/chat/')[1]?.split(/[?#]/)[0];

test.describe('V3 composer extras', () => {
  test.beforeEach(async ({ page, context }) => {
    await context.grantPermissions(['microphone', 'clipboard-read', 'clipboard-write'], { origin: (process.env.PW_BASE_URL || 'http://harness.localhost:8590') });
    await login(page, FULL_USER);
  });

  test('draft via real rail navigation + agent menu structure', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    await composer(page).fill('V3 DRAFT rail');
    await page.getByRole('link', { name: /Rich|rich/ }).first().click({ timeout: 5000 }).catch(async () => {
      await page.locator('a[href*="/chat/e2e-conv-"]').nth(2).click();
    });
    await page.waitForTimeout(1500);
    const afterRail = await composer(page).inputValue();
    const urlAfter = page.url();
    await page.getByRole('button', { name: 'New', exact: false }).first().click().catch(() => {});
    await page.waitForTimeout(1000);
    const afterNew = await composer(page).inputValue();
    // agent dropdown
    await gotoApp(page, VA);
    await page.locator('button:has-text("V3 Voice Agent")').first().click();
    await page.waitForTimeout(700);
    const items = await page.locator('[role=menu] *, [role=listbox] *, [data-radix-popper-content-wrapper] *').allInnerTexts();
    await shot(page, 'c07-agent-menu-light-1440');
    obs('draft-rail', { afterRail, urlAfter, afterNew, agentMenuTexts: items.slice(0, 12) });
  });

  test('agent switch keeps draft and focus', async ({ page }) => {
    await gotoApp(page, VA);
    await composer(page).fill('V3 switch draft');
    await page.locator('button:has-text("V3 Voice Agent")').first().click();
    await page.waitForTimeout(700);
    const opt = page.getByText('E2E Assistant', { exact: false }).last();
    const found = await opt.count();
    if (found) { await opt.click(); await page.waitForTimeout(1500); }
    obs('agent-switch2', { found, url: page.url(), value: await composer(page).inputValue(), focus: await page.evaluate(() => document.activeElement?.tagName), hdr: await page.locator('header, [class*=ChatWindowHeader]').first().innerText().catch(() => '') });
    await shot(page, 'c08-after-agent-switch-light-1440');
  });

  test('double-click Send on stream agent = Send then Stop (orphan conversation?)', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    await composer(page).fill(`V3 dbl2 ${Date.now()}`);
    const b = await sendBtn(page).boundingBox();
    await page.mouse.click(b!.x + b!.width / 2, b!.y + b!.height / 2);
    await page.waitForTimeout(120);
    const stopVisible = await page.getByRole('button', { name: 'Stop generating response' }).count();
    await page.mouse.click(b!.x + b!.width / 2, b!.y + b!.height / 2);
    await page.waitForTimeout(6000);
    obs('dbl-send-stop', { stopVisibleAfterFirstClick: stopVisible, url: page.url(), reqs: reqs.map((r) => r.url) });
    await shot(page, 'c09-double-click-send-light-1440');
  });
});

test.describe('V3 attachments', () => {
  test.beforeEach(async ({ page, context }) => {
    await context.grantPermissions(['microphone', 'clipboard-read', 'clipboard-write'], { origin: (process.env.PW_BASE_URL || 'http://harness.localhost:8590') });
    await login(page, FULL_USER);
  });

  test('single image attach -> upload -> send -> payload, model view', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    const multiple = await fileInput(page).getAttribute('multiple');
    const accept = await fileInput(page).getAttribute('accept');
    await fileInput(page).setInputFiles(path.join(FILES, 'e2e-image.png'));
    await expect(page.getByText('e2e-image.png').first()).toBeVisible();
    await page.waitForTimeout(2500);
    await shot(page, 'm01-image-attached-light-1440');
    const sendOk = !(await sendBtn(page).isDisabled());
    await composer(page).fill('V3 describe the attached image');
    await sendBtn(page).click();
    await expect(page).toHaveURL(/\/chat\/(?!new)/, { timeout: 30000 });
    await page.waitForTimeout(6000);
    await shot(page, 'm02-image-sent-light-1440');
    const conv = urlConv(page)!;
    const msgs = await convMessages(page, conv);
    await page.reload();
    await page.waitForLoadState('networkidle').catch(() => {});
    await page.waitForTimeout(2000);
    await shot(page, 'm02b-image-after-reload-light-1440');
    const imgInHistory = await page.locator('main img[src*="private/files"], main img[src*="e2e-image"], main [class*=attachment]').count();
    const body = await page.locator('body').innerText();
    obs('attach-image', { imgInHistory, multiple, accept, sendEnabledReady: sendOk, reqs: reqs.map((r) => ({ u: r.url, b: r.body.replace(/b64data=[^&]{40,}/, 'b64data=...').slice(0, 700) })), conv, msgs: msgs.map((m: any) => ({ role: m.role, kind: m.kind, file: m.file, content: String(m.content).slice(0, 300), attachments: m.attachments })), echo: body.slice(0, 1200) });
  });

  test('multiple files in picker, drag-drop, clipboard image paste', async ({ page }) => {
    await gotoApp(page, SA);
    let multiErr = '';
    try { await fileInput(page).setInputFiles([path.join(FILES, 'e2e-image.png'), path.join(FILES, 'e2e-notes.txt')]); } catch (e: any) { multiErr = String(e.message).split('\n')[0]; }
    await page.waitForTimeout(500);
    const afterMulti = await page.getByText(/e2e-(image|notes)/).count();
    // clean slate
    await gotoApp(page, SA);
    // drag & drop synthetic
    await page.evaluate(async () => {
      const form = document.querySelector('form')!;
      const dt = new DataTransfer();
      dt.items.add(new File(['hello'], 'dropped.txt', { type: 'text/plain' }));
      for (const t of ['dragenter', 'dragover', 'drop']) {
        form.dispatchEvent(new DragEvent(t, { dataTransfer: dt, bubbles: true, cancelable: true }));
      }
    });
    await page.waitForTimeout(1500);
    const dropped = await page.getByText('dropped.txt').count();
    // image paste: real clipboard + ctrl+v
    await page.evaluate(async () => {
      const c = document.createElement('canvas'); c.width = 8; c.height = 8; c.getContext('2d')!.fillRect(0, 0, 8, 8);
      const blob: Blob = await new Promise((r) => c.toBlob((b) => r(b!), 'image/png'));
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
    });
    await composer(page).click();
    await page.keyboard.press('Control+V');
    await page.waitForTimeout(1500);
    const pastedCard = await page.getByText(/image\.png|pasted|clipboard|\.png/i).count();
    // synthetic paste event with file
    await page.evaluate(() => {
      const ta = document.querySelector('textarea')!;
      const dt = new DataTransfer(); dt.items.add(new File(['x'], 'synthetic-paste.png', { type: 'image/png' }));
      ta.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
    });
    await page.waitForTimeout(1200);
    const synth = await page.getByText('synthetic-paste.png').count();
    await shot(page, 'm03-drop-paste-none-light-1440');
    obs('attach-gestures', { multiple: 'see attach-image', multiErr, afterMulti, dropShowsCard: dropped, ctrlVImageCard: pastedCard, syntheticPasteCard: synth, dragOverlay: await page.locator('[class*=drop], [data-dragging]').count() });
  });

  test('upload in flight: state, disabled controls; failure + remove + retry', async ({ page }) => {
    await gotoApp(page, SA);
    let mode: 'slow' | 'fail' | 'ok' = 'slow';
    await page.route('**/api/method/huf.ai.agent.chat.upload_file_attachment_web', async (route) => {
      if (mode === 'slow') { await new Promise((r) => setTimeout(r, 4000)); return route.continue(); }
      if (mode === 'fail') return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ exc_type: 'ValidationError', exception: 'boom', _server_messages: JSON.stringify([JSON.stringify({ message: 'Upload boom' })]) }) });
      return route.continue();
    });
    await composer(page).fill('V3 with slow upload');
    await fileInput(page).setInputFiles(path.join(FILES, 'e2e-notes.txt'));
    await page.waitForTimeout(600);
    const sendDisabledUploading = await sendBtn(page).isDisabled();
    const attachDisabled = await page.getByRole('button', { name: 'Attach file' }).isDisabled();
    const hasProgress = await page.locator('[role=progressbar], progress').count();
    const cardText = await page.getByText('e2e-notes.txt').first().locator('xpath=ancestor::*[3]').innerText().catch(() => '');
    const removeDuring = await page.getByRole('button', { name: /remove/i }).count();
    await shot(page, 'm04-uploading-light-1440');
    await page.waitForTimeout(4500);
    await page.getByText('e2e-notes.txt').first().waitFor();
    const readyRemove = await page.getByRole('button', { name: /remove/i }).count();
    await page.getByRole('button', { name: /remove/i }).first().click().catch(() => {});
    const afterRemove = await page.getByText('e2e-notes.txt').count();
    mode = 'fail';
    await fileInput(page).setInputFiles(path.join(FILES, 'e2e-notes.txt'));
    await page.waitForTimeout(1500);
    await shot(page, 'm05-upload-failed-light-1440');
    const errCard = await page.locator('main').first().innerText();
    const retryBtn = await page.getByRole('button', { name: /retry|try again/i }).count();
    const sendDisabledError = await sendBtn(page).isDisabled();
    const toasts = await page.locator('[data-sonner-toast]').allInnerTexts();
    mode = 'ok';
    await fileInput(page).setInputFiles(path.join(FILES, 'e2e-notes.txt'));
    await page.waitForTimeout(2500);
    const recovered = !(await sendBtn(page).isDisabled());
    obs('attach-states', { sendDisabledUploading, attachDisabled, hasProgress, cardText, removeDuring, readyRemove, afterRemove, retryBtn, sendDisabledError, toasts, errorCardHasText: /boom|fail/i.test(errCard), recoveredAfterRepick: recovered });
  });

  test('size and type limits', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    await fileInput(page).setInputFiles({ name: 'big.txt', mimeType: 'text/plain', buffer: Buffer.alloc(26 * 1024 * 1024, 97) });
    await page.waitForTimeout(2500);
    const toast1 = await page.locator('[data-sonner-toast]').allInnerTexts();
    const uploads1 = reqs.filter((r) => /upload_file/.test(r.url)).length;
    const card1 = await page.getByText('big.txt').count();
    await shot(page, 'm06-too-big-light-1440');
    await fileInput(page).setInputFiles({ name: 'run.exe', mimeType: 'application/x-msdownload', buffer: Buffer.from('MZ0000') });
    await page.waitForTimeout(2500);
    const card2 = await page.locator('main').first().innerText();
    const exeShown = /run\.exe/.test(card2);
    const exeErr = /not allowed|unsupported|type/i.test(card2);
    const sendOk = !(await sendBtn(page).isDisabled());
    await shot(page, 'm07-exe-light-1440');
    obs('attach-limits', { bigToast: toast1, bigUploadRequests: uploads1, bigCard: card1, exeShown, exeErr, sendEnabledAfterExe: sendOk });
  });

  test('no-upload agent: no attach, drop ignored', async ({ page }) => {
    await gotoApp(page, '/chat/new?agent=V3%20NoUpload%20Agent');
    await expect(composer(page)).toBeVisible();
    obs('no-upload', { attachBtn: await page.getByRole('button', { name: 'Attach file' }).count(), fileInputs: await page.locator('input[type=file]').count() });
  });

  test('attachment-only send (no text), text file reaches model', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    await fileInput(page).setInputFiles(path.join(FILES, 'e2e-image.png'));
    await page.waitForTimeout(2500);
    const enabled = !(await sendBtn(page).isDisabled());
    await sendBtn(page).click();
    await expect(page).toHaveURL(/\/chat\/(?!new)/, { timeout: 30000 });
    await page.waitForTimeout(6000);
    const conv = urlConv(page)!;
    const msgs = await convMessages(page, conv);
    await shot(page, 'm08-attach-only-light-1440');
    obs('attach-only', { enabled, conv, reqs: reqs.map((r) => ({ u: r.url, b: r.body.replace(/b64data=[^&]{40,}/, 'b64data=...').slice(0, 900) })), msgs: msgs.map((m: any) => ({ role: m.role, kind: m.kind, file: m.file, content: String(m.content).slice(0, 500) })), ui: (await page.locator('main').first().innerText()).slice(0, 800) });
  });

  test('audio file via picker: transcript path, stt_error, stt_empty', async ({ page }) => {
    await gotoApp(page, SA);
    const wav = fs.readFileSync(path.join(FILES, 'e2e-voice.wav'));
    const out: any = {};
    for (const nm of ['stt_error.wav', 'stt_empty.wav']) {
      await fileInput(page).setInputFiles({ name: nm, mimeType: 'audio/wav', buffer: wav });
      await page.waitForTimeout(2000);
      await composer(page).fill('V3 audio file');
      await sendBtn(page).click();
      await page.waitForTimeout(3500);
      out[nm] = { toasts: await page.locator('[data-sonner-toast]').allInnerTexts(), url: page.url(), ui: (await page.locator('main').first().innerText()).slice(0, 300) };
      await shot(page, `m09-${nm.split('.')[0]}-light-1440`);
      await gotoApp(page, SA);
    }
    await fileInput(page).setInputFiles(path.join(FILES, 'e2e-voice.wav'));
    await page.waitForTimeout(2000);
    await sendBtn(page).click();
    await page.waitForTimeout(9000);
    out.ok = { url: page.url(), ui: (await page.locator('main').first().innerText()).slice(0, 500) };
    await shot(page, 'm10-audio-file-ok-light-1440');
    obs('audio-file', out);
  });
});

test.describe('V3 audio (mic)', () => {
  test.beforeEach(async ({ page, context }) => {
    await context.grantPermissions(['microphone'], { origin: (process.env.PW_BASE_URL || 'http://harness.localhost:8590') });
    await login(page, FULL_USER);
  });
  const mic = (p: Page) => p.locator('button[title*="server STT"]').first();

  test('record start/stop in NEW chat; auto-send; reload parity (B-08)', async ({ page }) => {
    await gotoApp(page, SA);
    const reqs = track(page);
    await expect(mic(page)).toBeVisible();
    await mic(page).click();
    await page.waitForTimeout(2200);
    await shot(page, 'a01-recording-light-1440');
    const recordingSendHidden = await sendBtn(page).count();
    const cancelBtn = await page.getByRole('button', { name: /cancel|discard/i }).count();
    await mic(page).click();
    await page.waitForTimeout(500);
    await shot(page, 'a02-transcribing-light-1440');
    await expect(page.getByText(/mocked reply from the E2E harness/).first()).toBeVisible({ timeout: 45000 });
    await page.waitForTimeout(8000);
    await shot(page, 'a03-voice-sent-light-1440');
    const url1 = page.url();
    const live = (await page.locator('main').first().innerText()).slice(0, 700);
    const liveUser = await page.locator('audio').count();
    // second text message in same chat (history merge after stuck ref)
    await composer(page).fill('V3 follow-up after voice');
    await sendBtn(page).click();
    await page.waitForTimeout(7000);
    const live2 = (await page.locator('main').first().innerText()).slice(0, 900);
    const conv = urlConv(page)!;
    const msgsServer = await convMessages(page, conv);
    await page.reload();
    await page.waitForLoadState('networkidle').catch(() => {});
    await page.waitForTimeout(2000);
    const after = (await page.locator('main').first().innerText()).slice(0, 900);
    const afterUser = await page.locator('audio').count();
    await shot(page, 'a04-voice-after-reload-light-1440');
    obs('audio-new-chat', { recordingSendButtonCount: recordingSendHidden, cancelBtn, reqs: reqs.map((r) => ({ u: r.url, b: r.body.slice(0, 200) })), url1, conv, liveTranscriptCount: liveUser, afterReloadTranscriptCount: afterUser, serverMsgs: msgsServer.map((m: any) => ({ role: m.role, kind: m.kind, c: String(m.content).slice(0, 60) })), live, live2, after });
  });

  test('mic denied: recovery feedback', async ({ page }) => {
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
    });
    await gotoApp(page, SA);
    await mic(page).click();
    await page.waitForTimeout(1500);
    const toasts = await page.locator('[data-sonner-toast]').allInnerTexts();
    const alerts = await page.locator('[role=alert]').allInnerTexts();
    await shot(page, 'a05-mic-denied-light-1440');
    obs('mic-denied', { toasts, alerts, micStillEnabled: await mic(page).isEnabled() });
    await mic(page).click();
    await page.waitForTimeout(800);
    obs('mic-denied-retry', { toasts: await page.locator('[data-sonner-toast]').allInnerTexts() });
  });

  test('mic hidden for seeded agents with voice calls off; mic on existing chat; during send', async ({ page }) => {
    await gotoApp(page, '/chat/new?agent=E2E%20Assistant');
    await expect(composer(page)).toBeVisible();
    const seededMic = await page.locator('button[title*="server STT"]').count();
    await shot(page, 'a06-seeded-agent-no-mic-light-1440');
    await gotoApp(page, SA);
    await composer(page).fill('x');
    const micWithText = await page.locator('button[title*="server STT"]').count();
    obs('mic-visibility', { seededAgentWithSttModelMic: seededMic, micVisibleWhileTextTyped: micWithText });
  });

  test('narrow 400px composer with attach + mic', async ({ page }) => {
    await page.setViewportSize({ width: 400, height: 860 });
    await gotoApp(page, SA);
    await shot(page, 'c10-composer-light-400');
    await fileInput(page).setInputFiles(path.join(FILES, 'e2e-image.png'));
    await page.waitForTimeout(2500);
    await composer(page).fill('x\n'.repeat(12));
    await shot(page, 'c11-composer-attach-grown-light-400');
    obs('narrow', { hscroll: await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), sendVisible: await sendBtn(page).isVisible() });
  });

  for (const kind of ['stt_error', 'stt_empty']) {
    test(`mic recording with ${kind} (failure recovery)`, async ({ page }) => {
      await page.route('**/*upload_audio_and_transcribe_web*', async (route) => {
        const raw = route.request().postData() || '{}';
        let body: any; try { body = JSON.parse(raw); } catch { body = null; }
        if (body) { body.filename = `${kind}-${Date.now()}.webm`; return route.continue({ postData: JSON.stringify(body) }); }
        return route.continue();
      });
      await gotoApp(page, SA);
      await mic(page).click();
      await page.waitForTimeout(1800);
      const respP = page.waitForResponse((r) => r.url().includes('upload_audio_and_transcribe_web'));
      await mic(page).click();
      const resp = await respP;
      const respBody = (await resp.text().catch(() => '')).slice(0, 200);
      await page.waitForTimeout(600);
      const toasts = await page.locator('[data-sonner-toast]').allInnerTexts();
      const micOk = await mic(page).isEnabled();
      const bubbles = await page.locator('audio').count();
      await shot(page, `a07-${kind}-light-1440`);
      // can recover with a successful take
      await page.unroute('**/*upload_audio_and_transcribe_web*');
      await mic(page).click();
      await page.waitForTimeout(1800);
      await mic(page).click();
      await expect(page.getByText(/mocked reply from the E2E harness/).first()).toBeVisible({ timeout: 45000 });
      obs(`mic-${kind}`, { respBody, toasts, micEnabledAfter: micOk, audioBubblesAfterFailure: bubbles, recoveredOnRetry: true, url: page.url() });
    });
  }
});
