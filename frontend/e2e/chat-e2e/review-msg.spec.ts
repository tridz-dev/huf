import { test, expect, login, gotoApp, composer, FULL_USER } from './helpers';
import type { Page } from '@playwright/test';
import fs from 'node:fs';
const OUT = `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/after/review-msg`;
fs.mkdirSync(OUT, { recursive: true });
const TOOLS = 'E2E Tools Agent', STREAM = 'E2E Streaming Agent';
const shot = (p: Page, n: string) => p.screenshot({ path: `${OUT}/${n}.png` });
const body = (p: Page) => p.locator('body').innerText();
const cid = (p: Page) => p.url().match(/\/chat\/([^/?#]+)/)?.[1] ?? '';
async function newChat(p: Page, agent: string) { await gotoApp(p, `/chat/new?agent=${encodeURIComponent(agent)}`); await expect(composer(p)).toBeVisible(); }
async function send(p: Page, t: string) { await composer(p).fill(t); await p.getByRole('button', { name: 'Send message' }).click(); }
async function msgs(p: Page, conv: string) {
  const r = await p.request.get(`/api/resource/Agent Message?filters=${encodeURIComponent(JSON.stringify([['conversation','=',conv]]))}&fields=${encodeURIComponent(JSON.stringify(['name','kind','is_agent_message','content','creation','visibility','context_policy','tool_name','tool_status']))}&order_by=creation asc,name asc&limit_page_length=100`);
  return (await r.json()).data as any[];
}
const log = (n: string, v: unknown) => fs.appendFileSync(`${OUT}/results.log`, `${n}: ${typeof v === 'string' ? v : JSON.stringify(v)}\n`);
test.describe.configure({ mode: 'serial' });
test.beforeEach(async ({ page }) => { await login(page, FULL_USER); });

test('T1 tool_single live', async ({ page }) => {
  test.setTimeout(150_000);
  await newChat(page, TOOLS);
  await send(page, 'RM tool_single [[scenario:tool_single]] add numbers');
  const seen: string[] = []; const t0 = Date.now();
  while (Date.now() - t0 < 60000) {
    const t = await body(page);
    const f = [/Running/i.test(t) && 'running', /\bdone\b/.test(t) && 'done', /total is|sum is|added/i.test(t) && 'answer'].filter(Boolean).join(',');
    if (seen[seen.length-1] !== f) { seen.push(f as string); if (f.includes('running')) await shot(page, 'T1-running'); }
    if (f.includes('answer')) break;
    await page.waitForTimeout(300);
  }
  log('T1 timeline', seen);
  await page.waitForTimeout(2500);
  await shot(page, 'T1-live-final');
  log('T1 text', (await body(page)).slice(-600));
  const id = cid(page);
  await page.getByText('test_deterministic_add').first().click().catch(()=>{});
  await page.waitForTimeout(500);
  await shot(page, 'T1-tool-expanded');
  log('T1 expanded', (await body(page)).slice(-700));
  await page.reload(); await page.waitForLoadState('networkidle'); await page.waitForTimeout(2000);
  await shot(page, 'T1-reload');
  log('T1 stored', (await msgs(page, id)).map(m => `${m.kind}|${m.is_agent_message}|${(m.content||'').slice(0,70).replace(/\n/g,' ')}`));
  // action row hover
  const ans = page.getByText(/total is|sum is/i).last(); await ans.hover(); await page.waitForTimeout(400); await shot(page, 'T1-hover-actions');
  log('T1 buttons', await page.locator('button[aria-label]').evaluateAll(els => els.map(e => e.getAttribute('aria-label')).filter(Boolean).slice(-12)));
});

test('T2 error_429 + retry + reload', async ({ page }) => {
  test.setTimeout(240_000);
  await newChat(page, TOOLS);
  await send(page, 'RM err429 [[scenario:error_429]] go');
  await expect(page.getByText('Agent run failed')).toBeVisible({ timeout: 100000 });
  await page.waitForTimeout(1500); await shot(page, 'T2-error-live');
  log('T2 alert', await page.getByRole('alert').count());
  log('T2 retry btn', await page.getByRole('button', { name: /retry/i }).count());
  const id = cid(page); log('T2 url', page.url());
  await page.reload(); await page.waitForLoadState('networkidle'); await page.waitForTimeout(2500);
  await shot(page, 'T2-error-reload');
  log('T2 reload alert', await page.getByRole('alert').count());
  log('T2 reload text', (await body(page)).slice(-300));
  log('T2 stored before retry', (await msgs(page, id)).map(m => `${m.kind}|${m.is_agent_message}|${(m.content||'').slice(0,50)}|${m.visibility}|${m.context_policy}`));
  await page.getByRole('button', { name: /retry/i }).first().click();
  await page.waitForTimeout(8000); await shot(page, 'T2-after-retry');
  log('T2 user bubbles after retry', await page.getByText('RM err429', { exact: false }).count());
  log('T2 stored after retry', (await msgs(page, id)).map(m => `${m.kind}|${m.is_agent_message}|${(m.content||'').slice(0,50)}|${m.visibility}|${m.context_policy}`));
});

test('T3 regenerate text_plain', async ({ page }) => {
  test.setTimeout(150_000);
  await newChat(page, STREAM);
  await send(page, 'RM regen [[scenario:text_plain]] hello');
  await expect(page.getByRole('button', { name: 'Regenerate response' }).first()).toBeVisible({ timeout: 60000 });
  await page.waitForTimeout(2000);
  const id = cid(page); await shot(page, 'T3-before');
  log('T3 before stored', (await msgs(page, id)).map(m => `${m.name}|${m.kind}|${m.is_agent_message}|${(m.content||'').slice(0,40)}|${m.visibility}|${m.context_policy}`));
  await page.getByRole('button', { name: 'Regenerate response' }).last().click();
  await page.waitForTimeout(8000);
  await shot(page, 'T3-after-regen');
  log('T3 user bubbles', await page.locator('.is-user').count());
  log('T3 after stored', (await msgs(page, id)).map(m => `${m.name}|${m.kind}|${m.is_agent_message}|${(m.content||'').slice(0,40)}|${m.visibility}|${m.context_policy}`));
  await page.reload(); await page.waitForLoadState('networkidle'); await page.waitForTimeout(2500);
  await shot(page, 'T3-reload');
  log('T3 reload user bubbles', await page.locator('.is-user').count());
  log('T3 reload assistant count', await page.locator('.is-assistant').count());
  // second regenerate
  await page.getByRole('button', { name: 'Regenerate response' }).last().click();
  await page.waitForTimeout(8000);
  log('T3 2nd regen user bubbles', await page.locator('.is-user').count());
  log('T3 2nd stored', (await msgs(page, id)).map(m => `${m.name}|${m.is_agent_message}|${m.visibility}|${m.context_policy}`));
});

test('T4 approval deny + approve reload', async ({ page }) => {
  test.setTimeout(200_000);
  for (const decision of ['Deny', 'Approve']) {
    await newChat(page, TOOLS);
    await send(page, `RM approval ${decision} [[scenario:tool_approval]] notify`);
    await expect(page.getByRole('button', { name: decision, exact: true })).toBeVisible({ timeout: 60000 });
    await page.waitForTimeout(1000); await shot(page, `T4-${decision}-pending`);
    log(`T4 ${decision} pending text`, (await body(page)).slice(-400));
    await page.getByRole('button', { name: decision, exact: true }).click();
    await page.waitForTimeout(9000); await shot(page, `T4-${decision}-decided-live`);
    log(`T4 ${decision} live has confirmation_result`, /confirmation_result/.test(await body(page)));
    log(`T4 ${decision} live text`, (await body(page)).slice(-300));
    const id = cid(page);
    await page.reload(); await page.waitForLoadState('networkidle'); await page.waitForTimeout(2500);
    await shot(page, `T4-${decision}-reload`);
    const t = await body(page);
    log(`T4 ${decision} reload`, { json: /confirmation_result/.test(t), expired: /Expired/.test(t), approved: /Approved/.test(t), denied: /Denied|Not approved/.test(t) });
    log(`T4 ${decision} stored`, (await msgs(page, id)).map(m => `${m.kind}|${(m.content||'').slice(0,60).replace(/\n/g,' ')}`));
  }
});

test('T5 stop slow_stream', async ({ page }) => {
  test.setTimeout(120_000);
  await newChat(page, STREAM);
  await send(page, 'RM stop [[scenario:slow_stream]] go');
  await page.waitForTimeout(3500);
  await shot(page, 'T5-streaming');
  await page.getByRole('button', { name: /stop/i }).first().click();
  await page.waitForTimeout(2500); await shot(page, 'T5-stopped-live');
  log('T5 live', { stopped: await page.getByTestId('stopped-notice').count(), failed: /Agent run failed/.test(await body(page)), url: page.url(), partial: (await body(page)).slice(-250) });
  await page.reload(); await page.waitForLoadState('networkidle'); await page.waitForTimeout(2500);
  await shot(page, 'T5-stopped-reload');
  log('T5 reload', { stopped: await page.getByTestId('stopped-notice').count(), failed: /Agent run failed/.test(await body(page)), text: (await body(page)).slice(-250) });
});

test('T6 long_reply scroll follow + jump', async ({ page }) => {
  test.setTimeout(120_000);
  await newChat(page, STREAM);
  await send(page, 'RM long [[scenario:long_reply]] go');
  const lg = page.getByRole('log');
  const gaps: number[] = [];
  for (let i = 0; i < 8; i++) { await page.waitForTimeout(1500); gaps.push(await lg.evaluate((e: any) => Math.round(e.scrollHeight - e.scrollTop - e.clientHeight)).catch(() => -1)); }
  log('T6 gaps while streaming', gaps); await shot(page, 'T6-follow');
  await page.waitForTimeout(5000);
  await lg.evaluate((e: any) => { e.scrollTop = 0; }); await page.waitForTimeout(500);
  log('T6 jump visible', await page.getByTestId('jump-to-bottom').count()); await shot(page, 'T6-scrolled-up');
  await page.getByTestId('jump-to-bottom').click(); await page.waitForTimeout(800);
  log('T6 gap after jump', await lg.evaluate((e: any) => Math.round(e.scrollHeight - e.scrollTop - e.clientHeight)));
  log('T6 log attrs', await lg.evaluate((e: any) => ({ role: e.getAttribute('role'), label: e.getAttribute('aria-label'), live: e.getAttribute('aria-live'), tab: e.getAttribute('tabindex') })));
  log('T6 articles', await page.getByRole('article').count());
});

test('T7 injected rich content', async ({ page }) => {
  test.setTimeout(120_000);
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(3000);
  const lg = page.getByRole('log');
  const scrollTo = async (txt: string | RegExp, n: string) => { const l = page.getByText(txt).first(); await l.scrollIntoViewIfNeeded().catch(()=>{}); await page.waitForTimeout(800); await shot(page, n); };
  await scrollTo(/Energy/, 'T7-math');
  log('T7 katex-display', await page.locator('.katex-display').count()); log('T7 katex', await page.locator('.katex').count());
  log('T7 math text', await page.getByText(/Energy/).first().evaluate((e: any) => e.closest('div.space-y-4')?.innerText));
  await scrollTo(/Data image/, 'T7-images');
  log('T7 imgs', await page.locator('img').evaluateAll(els => els.map((e: any) => [e.getAttribute('src')?.slice(0, 40), e.naturalWidth])));
  log('T7 click-to-load', await page.getByRole('button', { name: /load|show image/i }).count() + ' / ' + (await page.locator('[data-testid*=image]').count()));
  await scrollTo(/Style test/, 'T7-style-mermaid');
  log('T7 style leak', /body\{background|leak/.test(await body(page)));
  log('T7 mermaid err', await page.getByText(/couldn't|could not|invalid|syntax|Try again/i).count());
  log('T7 incomplete', await page.getByText(/Artifact incomplete/).count());
  await scrollTo(/big\.py/, 'T7-big');
  log('T7 big code heights', await page.locator('[data-testid*=bounded], [role=region]').evaluateAll(els => els.map((e: any) => Math.round(e.getBoundingClientRect().height))));
  log('T7 show all', await page.getByRole('button', { name: /show all/i }).count());
  log('T7 frame', await page.locator('iframe').evaluateAll(els => els.map((e: any) => [e.getAttribute('sandbox'), Math.round(e.getBoundingClientRect().height)])));
  log('T7 tabs', await page.locator('[role=tab]').evaluateAll(els => els.map((e: any) => [e.getAttribute('aria-selected'), e.getAttribute('aria-controls'), !!document.getElementById(e.getAttribute('aria-controls')||'x')])));
});

test('T8 artifacts dark + tabs + rich + tools + failed + files', async ({ page }) => {
  test.setTimeout(150_000);
  await gotoApp(page, '/chat/e2e-conv-artifacts'); await page.waitForTimeout(3000);
  log('T8 tabs light', await page.locator('[role=tab]').evaluateAll(els => els.map((e: any) => [e.textContent, e.getAttribute('aria-selected'), e.getAttribute('aria-controls'), !!document.getElementById(e.getAttribute('aria-controls')||'x')])));
  log('T8 tablists/panels', [await page.locator('[role=tablist]').count(), await page.locator('[role=tabpanel]').count()]);
  const src = page.getByRole('tab', { name: 'Source' }).first(); await src.focus(); await page.keyboard.press('ArrowLeft'); await page.waitForTimeout(300);
  log('T8 arrow key selected', await page.locator('[role=tab][aria-selected=true]').evaluateAll(els => els.map(e => e.textContent)));
  await page.getByRole('tab', { name: 'Source' }).first().click(); await page.waitForTimeout(500); await shot(page, 'T8-source-tab');
  await page.getByRole('tab', { name: 'Preview' }).first().click();
  // dark
  await page.evaluate(() => localStorage.setItem('huf.color-scheme', 'dark'));
  await page.reload(); await page.waitForLoadState('networkidle'); await page.waitForTimeout(3000);
  log('T8 html theme', await page.evaluate(() => document.documentElement.getAttribute('data-theme') + '|' + document.documentElement.className));
  for (let i = 0; i < 4; i++) { const h = page.getByText(/Preview/).nth(i); }
  await shot(page, 'T8-dark-top');
  const frames = page.locator('iframe'); log('T8 iframes', await frames.count());
  const n = await frames.count();
  for (let i = 0; i < n; i++) { await frames.nth(i).scrollIntoViewIfNeeded(); await page.waitForTimeout(600); await shot(page, `T8-dark-frame${i}`);
    try { const fr = await frames.nth(i).contentFrame(); log(`T8 frame${i} bg`, await fr!.evaluate(() => [document.documentElement.getAttribute('data-theme'), getComputedStyle(document.body).backgroundColor, document.body.innerText.slice(0,40)])); } catch (e) { log(`T8 frame${i} bg`, String(e).slice(0,80)); } }
  await page.evaluate(() => localStorage.setItem('huf.color-scheme', 'light'));
});

test('T9 rich + actions + 15px + gap + thumbs + U-12', async ({ page }) => {
  test.setTimeout(120_000);
  await gotoApp(page, '/chat/e2e-conv-rich'); await page.waitForTimeout(3000);
  await shot(page, 'T9-rich');
  log('T9 font', await page.locator('.is-assistant .space-y-4 p').first().evaluate((e: any) => getComputedStyle(e).fontSize));
  log('T9 user font', await page.locator('.is-user').first().evaluate((e: any) => getComputedStyle(e.querySelector('div')!).fontSize));
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(2500);
  // gap between turns: distance from message bottoms to next message tops
  const rects = await page.locator('.is-assistant, .is-user').evaluateAll(els => els.map((e: any) => { const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)]; }));
  log('T9 rects', rects.slice(-8));
  const last = page.locator('.is-assistant').last(); await last.hover(); await page.waitForTimeout(400); await shot(page, 'T9-hover-last');
  log('T9 last actions', await last.locator('button[aria-label]').evaluateAll(els => els.map(e => e.getAttribute('aria-label'))));
  const first = page.locator('.is-assistant').first(); await first.scrollIntoViewIfNeeded();
  log('T9 first row opacity at rest', await first.locator('div.absolute').last().evaluate((e: any) => getComputedStyle(e).opacity).catch(() => 'none'));
  await first.locator('button[aria-label="Copy response"]').focus(); await page.waitForTimeout(300);
  log('T9 first row opacity focus', await first.locator('div.absolute').last().evaluate((e: any) => getComputedStyle(e).opacity).catch(() => 'none'));
  await page.keyboard.press('Tab'); await page.keyboard.press('Tab'); await page.keyboard.press('Enter'); await page.waitForTimeout(500); await shot(page, 'T9-menu');
  log('T9 menu items', await page.getByRole('menuitem').allTextContents());
  const fbPosts: string[] = []; page.on('request', (r) => { if (r.method() === 'POST' && /Feedback|feedback/.test(r.url())) fbPosts.push(r.url()); });
  await page.getByRole('menuitem', { name: /^Helpful/ }).click(); await page.waitForTimeout(1200);
  log('T9 pressed', await page.getByTestId('feedback-pressed').count());
  await shot(page, 'T9-thumb-pressed');
  await first.locator('button[aria-label="More actions"]').click(); await page.waitForTimeout(300);
  log('T9 menu2', await page.getByRole('menuitem').evaluateAll(els => els.map((e: any) => [e.textContent, e.getAttribute('aria-disabled') || e.hasAttribute('data-disabled')])));
  await page.keyboard.press('Escape');
  log('T9 fb posts', fbPosts.length);
  // copy user toast
  await page.locator('.is-user').first().hover(); const cu = page.getByRole('button', { name: /Cop(y|ied)/ }).first();
  await page.locator('.is-user').first().locator('button').first().click().catch(()=>{}); await page.waitForTimeout(400); await shot(page, 'T9-copy-user');
  log('T9 toast', await page.locator('[data-sonner-toast]').allTextContents());
});

test('T10 tools seeded + failed + files + approval history', async ({ page }) => {
  test.setTimeout(120_000);
  await gotoApp(page, '/chat/e2e-conv-tools'); await page.waitForTimeout(3000);
  await shot(page, 'T10-tools-top');
  const lg = page.getByRole('log'); await lg.evaluate((e: any) => e.scrollTop = e.scrollHeight); await page.waitForTimeout(500); await shot(page, 'T10-tools-bottom');
  log('T10 text', (await lg.innerText()).replace(/\n+/g, ' | ').slice(-900));
  await page.getByText(/Ran 2 tools/).first().click().catch(()=>{}); await page.waitForTimeout(500); await shot(page, 'T10-group-expanded');
  await gotoApp(page, '/chat/e2e-conv-failed'); await page.waitForTimeout(3000); await shot(page, 'T10-failed');
  log('T10 failed', { alert: await page.getByRole('alert').count(), retry: await page.getByRole('button', { name: /retry/i }).count(), txt: (await page.getByRole('log').innerText()).replace(/\n+/g, ' | ').slice(-300) });
  await gotoApp(page, '/chat/e2e-conv-files'); await page.waitForTimeout(3500); await shot(page, 'T10-files');
  log('T10 files imgs', await page.getByRole('log').locator('img').evaluateAll(els => els.map((e: any) => [e.getAttribute('src')?.slice(0,50), e.naturalWidth])));
  log('T10 files chips', (await page.getByRole('log').innerText()).replace(/\n+/g, ' | ').slice(0, 700));
  await gotoApp(page, '/chat/e2e-conv-approval-done'); await page.waitForTimeout(3000); await shot(page, 'T10-approval-done');
  log('T10 approval-done', { json: /confirmation_result/.test(await body(page)), expired: /Expired/.test(await body(page)), txt: (await page.getByRole('log').innerText()).replace(/\n+/g, ' | ').slice(0, 500) });
});

test('T11 thumbs live', async ({ page }) => {
  test.setTimeout(120_000);
  await newChat(page, STREAM);
  await send(page, 'RM thumbs [[scenario:text_plain]] hi');
  await expect(page.getByRole('button', { name: 'More actions' }).first()).toBeVisible({ timeout: 60000 }); await page.waitForTimeout(2000);
  const resp: string[] = [];
  page.on('response', async (r) => { if (r.request().method() === 'POST' && /eedback/.test(r.url())) resp.push(`${r.status()} ${r.url().slice(-60)} ${(await r.text()).slice(0, 300)}`); });
  await page.getByRole('button', { name: 'More actions' }).last().click();
  await page.getByRole('menuitem', { name: /^Helpful/ }).click(); await page.waitForTimeout(2000);
  log('T11 responses', resp); log('T11 pressed', await page.getByTestId('feedback-pressed').count()); await shot(page, 'T11-thumb');
  await page.getByRole('button', { name: 'More actions' }).last().click(); await page.waitForTimeout(300);
  log('T11 menu2', await page.getByRole('menuitem').allTextContents()); await shot(page, 'T11-menu2');
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: 'More actions' }).last().click();
  await page.getByRole('menuitem', { name: /Helpful/ }).click({ force: true }).catch(() => {}); await page.waitForTimeout(1500);
  log('T11 responses after repeat', resp);
});

test('T12 doc preview dark', async ({ page }) => {
  test.setTimeout(90_000);
  await page.addInitScript(() => localStorage.setItem('huf.color-scheme', 'dark'));
  await gotoApp(page, '/chat/e2e-conv-artifacts'); await page.waitForTimeout(3500);
  const card = page.getByText('Meeting notes').first(); await card.scrollIntoViewIfNeeded(); await page.waitForTimeout(800);
  await shot(page, 'T12-doc-card-dark');
  for (const f of page.frames()) { if (f === page.mainFrame()) continue; try { log('T12 frame', await f.evaluate(() => ({ theme: document.documentElement.getAttribute('data-theme'), cls: document.documentElement.className, bg: getComputedStyle(document.body).backgroundColor, color: getComputedStyle(document.body).color, h: document.documentElement.scrollHeight, txt: document.body.innerText.slice(0, 50) }))); } catch (e) { log('T12 frame err', String(e).slice(0, 100)); } }
  log('T12 iframes', await page.locator('iframe').evaluateAll(els => els.map((e: any) => [e.getAttribute('title'), e.getAttribute('sandbox'), Math.round(e.getBoundingClientRect().height), (e.srcdoc||'').slice(0,200)])));
});
test('T13 thumbs mocked success', async ({ page }) => {
  test.setTimeout(90_000);
  let posts = 0;
  await page.route('**/api/resource/Agent%20Run%20Feedback*', (r) => { if (r.request().method() === 'POST') posts++; return r.fulfill({ json: { data: { name: 'FB-1' } } }); });
  await gotoApp(page, '/chat/e2e-conv-tools'); await page.waitForTimeout(3000);
  await page.getByRole('button', { name: 'More actions' }).first().click();
  await page.getByRole('menuitem', { name: /^Helpful/ }).click(); await page.waitForTimeout(1000);
  log('T13 pressed', await page.getByTestId('feedback-pressed').count()); await shot(page, 'T13-thumb-pressed');
  await page.getByRole('button', { name: 'More actions' }).first().click();
  log('T13 menu', await page.getByRole('menuitem').evaluateAll(els => els.map((e: any) => [e.textContent, e.getAttribute('aria-disabled'), e.getAttribute('data-disabled')])));
  await page.getByRole('menuitem', { name: /Helpful/ }).click({ force: true }).catch(()=>{}); await page.waitForTimeout(800);
  log('T13 posts', posts);
});

test('T14 B-09 still running after 11 min', async ({ page }) => {
  test.setTimeout(90_000);
  await page.clock.install();
  await gotoApp(page, '/chat/e2e-conv-tools'); await page.waitForTimeout(3000);
  await shot(page, 'T14-before');
  for (let i = 0; i < 12; i++) { await page.clock.fastForward(60_000); await page.waitForTimeout(400); }
  await page.waitForTimeout(1500); await shot(page, 'T14-after-11min');
  const t = await page.getByRole('log').innerText();
  log('T14', { failed: /Agent run failed|Failed/.test(t), hint: await page.getByTestId('still-running-hint').count(), tail: t.replace(/\n+/g, ' | ').slice(-250) });
  if (await page.getByTestId('still-running-hint').count()) { await page.getByRole('button', { name: /check status/i }).click(); await page.waitForTimeout(1500); await shot(page, 'T14-checked'); log('T14 after check', { hint: await page.getByTestId('still-running-hint').count() }); }
});
test('T15 V4-10 history 500 + skeleton, V4-12 offline', async ({ page, context }) => {
  test.setTimeout(120_000);
  let fail = true;
  await page.route('**/api/resource/Agent%20Message*', (r) => fail ? r.fulfill({ status: 500, contentType: 'application/json', body: '{"exc_type":"ValidationError","exception":"boom secret trace"}' }) : r.continue());
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(3000);
  await shot(page, 'T15-history-error');
  log('T15 error', { alert: await page.getByRole('alert').count(), raw: /boom|ValidationError/.test(await body(page)), retry: await page.getByRole('button', { name: /try again|retry/i }).count() });
  fail = false; await page.getByRole('button', { name: /try again|retry/i }).first().click(); await page.waitForTimeout(2500); await shot(page, 'T15-after-retry');
  log('T15 recovered', (await page.getByRole('log').innerText()).slice(0, 80));
  await page.unroute('**/api/resource/Agent%20Message*');
  await newChat(page, TOOLS); await context.setOffline(true);
  await send(page, 'RM offline'); await page.waitForTimeout(3000); await shot(page, 'T15-offline');
  log('T15 offline', { alert: await page.getByRole('alert').count(), txt: await page.getByRole('alert').first().innerText().catch(() => 'none') });
  await context.setOffline(false);
});
