import { test, expect, login, gotoApp, setScheme, FULL_USER, PASSWORD } from './helpers';
import type { Page } from '@playwright/test';
import fs from 'node:fs';
const AXE = '/tmp/claude-1000/-home-ubuntu-Code-Huf/56c62cee-e12d-42a3-a074-90c1ef4c3d8e/scratchpad/axe/node_modules/axe-core/axe.min.js';
const PW = process.env.RSHELL_PW!;
const OUT = `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/after/review-shell`;
const RES = '/tmp/claude-1000/results.jsonl';
function chk(id: string, ok: boolean, note = '') { fs.appendFileSync(RES, JSON.stringify({ id, ok, note }) + '\n'); console.log(`CHK ${ok ? 'PASS' : 'FAIL'} ${id} ${note}`); }
async function snap(page: Page, name: string) { await page.screenshot({ path: `${OUT}/${name}.png` }); }
async function start(page: Page, scheme: 'light' | 'dark' = 'light', w = 1440, h = 900) {
  await page.setViewportSize({ width: w, height: h });
  await setScheme(page, scheme);
  await login(page, 'Administrator', PW);
}
const rows = (page: Page) => page.locator('aside a[href*="/chat/"]:not([href$="/new"]):not([href*="/projects"]):not([href$="/trash"]):not([href$="/scheduled"]):not([href$="/artifacts"])');

test.skip('A1 gap token + B-13 + labels', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-populated');
  await page.waitForTimeout(1500);
  const tok = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--chat-turn-gap').trim());
  chk('turn-gap-token', tok === '22px' || tok === '1.375rem', tok);
  const gaps = await page.evaluate(() => {
    const a = [...document.querySelectorAll('[role=log] article')] as HTMLElement[];
    return a.slice(0, 6).map((e, i, arr) => i ? Math.round(e.getBoundingClientRect().top - arr[i-1].getBoundingClientRect().bottom) : 0).slice(1);
  });
  chk('turn-gap-measured', gaps.length > 0, JSON.stringify(gaps));
  await snap(page, 'turn-gap-1440-light');
  for (const url of ['/chat/new?agent=E2E Tools Agent', '/chat/projects', '/chat/e2e-conv-populated']) {
    await gotoApp(page, url); await page.waitForTimeout(1200);
    const hrefs = await rows(page).evaluateAll((els) => els.map((e) => (e as HTMLAnchorElement).getAttribute('href')));
    const labels = await rows(page).evaluateAll((els) => els.map((e) => (e.textContent || '').trim()));
    const agents = new Set(labels.map((l) => ['E2E Tools Agent','E2E Assistant','E2E Streaming Agent','Hub Orchestrator','E2E Restricted Agent'].filter((a) => l.endsWith(a))[0] || '?'));
    chk('B-13 ' + url, hrefs.length >= 15 && agents.size >= 3, `rows=${hrefs.length} agents=${[...agents]}`);
    chk('B-13 unique ' + url, new Set(hrefs).size === hrefs.length, `dups=${hrefs.length - new Set(hrefs).size}`);
    chk('B-17 ' + url, !hrefs.some((h) => /archived|trashed/.test(h!)), '');
    await snap(page, 'b13-rail-' + url.replace(/[^a-z0-9]+/gi, '_') + '-1440-light');
    fs.writeFileSync('/tmp/claude-1000/labels-' + url.replace(/[^a-z0-9]+/gi, '_') + '.txt', labels.join('\n'));
  }
  await page.getByRole('button', { name: 'A Administrator' }).count();
});

async function api(page: Page, method: string, body: any = {}) {
  return page.evaluate(async ([m, b]) => {
    const r = await fetch('/api/method/' + m, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': (window as any).csrf_token || (document.cookie.match(/csrf_token=([^;]+)/)||[])[1] || '' }, body: JSON.stringify(b) });
    return { status: r.status, text: (await r.text()).slice(0, 400) };
  }, [method, body] as const);
}
const row = (page: Page, id: string) => page.locator(`aside a[href$="/chat/${id}"]`).first();

test.skip('A2 pin dedupe B-16, B-17 pinned, menu items', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1000);
  await row(page, 'e2e-conv-yesterday').click({ button: 'right' });
  if (await page.getByRole('menuitem', { name: /^Unpin$/ }).count()) { await page.getByRole('menuitem', { name: /^Unpin$/ }).click(); await page.waitForTimeout(1000); await row(page, 'e2e-conv-yesterday').click({ button: 'right' }); }
  const items = await page.getByRole('menuitem').allInnerTexts();
  chk('menu-items', true, items.join(' | '));
  await snap(page, 'menu-rail-1440-light');
  await page.getByRole('menuitem', { name: /^Pin$/ }).click();
  await page.waitForTimeout(1200);
  const pinned = await page.locator('aside').getByText('Yesterday').count();
  const hrefs = await rows(page).evaluateAll((els) => els.map((e) => e.getAttribute('href')));
  const n = hrefs.filter((h) => h!.endsWith('e2e-conv-yesterday')).length;
  chk('B-16 pinned once', n === 1, `occurrences=${n} total=${hrefs.length}`);
  await snap(page, 'b16-pinned-once-1440-light');
  // B-17 pinned: archive the pinned chat through API then reload
  const r = await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: 'e2e-conv-yesterday', status: 'Archived' });
  chk('api-archive', r.status === 200, r.status + ' ' + r.text.slice(0, 150));
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1200);
  const n2 = (await rows(page).evaluateAll((els) => els.map((e) => e.getAttribute('href')))).filter((h) => h!.endsWith('e2e-conv-yesterday')).length;
  chk('B-17 archived+pinned excluded from rail', n2 === 0, `occ=${n2}`);
  const pj = await page.request.get('/api/method/huf.ai.project_api.get_pinned_conversations');
  chk('B-17 pinned api excludes archived', !(await pj.text()).includes('e2e-conv-yesterday'), '');
  await snap(page, 'b17-archived-pinned-excluded-1440-light');
  await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: 'e2e-conv-yesterday', status: 'Active' });
  await row(page, 'e2e-conv-yesterday').count();
});

test.skip('A3 B-12 rename, U-22, U-06', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-project-alpha'); await page.waitForTimeout(1200);
  const h1 = page.locator('h1').first();
  const crumb = page.locator('header a[href*="/chat/projects/"], a[href*="/chat/projects/rd91fsebti"]').last();
  chk('U-06 crumb visible', await crumb.isVisible(), (await crumb.textContent()) || '');
  await snap(page, 'u06-crumb-1440-light');
  // rename via header dblclick
  const t0 = Date.now();
  await page.getByRole('button', { name: /^Alpha: kickoff notes/ }).first().dblclick();
  await page.waitForTimeout(500);
  await snap(page, 'dblclick-rename-start-1440-light');
  const inp = page.locator('header input, input[aria-label*="itle"]').first();
  chk('dblclick shows input', await inp.count() > 0 && await inp.isVisible());
  await page.keyboard.press('Control+A'); await page.keyboard.type('Alpha renamed A');
  await page.keyboard.press('Enter');
  await page.waitForTimeout(250);
  const hdr = await h1.textContent(); const railTxt = await row(page, 'e2e-conv-project-alpha').textContent();
  chk('B-12 dblclick header+rail update <1s', /Alpha renamed A/.test(hdr || '') && /Alpha renamed A/.test(railTxt || ''), `h1=${hdr} rail=${railTxt} ms=${Date.now() - t0}`);
  await page.waitForTimeout(500);
  await snap(page, 'b12-after-rename-1440-light');
  // rename via rail context menu
  await row(page, 'e2e-conv-project-alpha').click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'Rename' }).click();
  await page.keyboard.press('Control+A'); await page.keyboard.type('Alpha renamed B'); await page.keyboard.press('Enter');
  await page.waitForTimeout(300);
  chk('B-12 rail ctx rename -> header', /Alpha renamed B/.test((await h1.textContent()) || ''), await h1.textContent() || '');
  // rename via header menu
  await page.getByRole('button', { name: 'Conversation actions' }).click();
  const hm = await page.getByRole('menuitem').allInnerTexts();
  chk('header-menu-items', true, hm.join(' | '));
  await snap(page, 'header-menu-1440-light');
  await page.getByRole('menuitem', { name: 'Rename' }).click();
  await page.keyboard.press('Control+A'); await page.keyboard.type('Alpha: kickoff notes'); await page.keyboard.press('Enter');
  await page.waitForTimeout(300);
  chk('B-12 header menu rename -> header+rail', /Alpha: kickoff notes/.test((await h1.textContent()) || '') && /Alpha: kickoff notes/.test((await row(page, 'e2e-conv-project-alpha').textContent()) || ''), '');
  // pinned row rename propagation
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1000);
  const pin = row(page, 'e2e-conv-pinned-1');
  await pin.click(); await page.waitForTimeout(800);
  await page.getByRole('button', { name: /^Pinned: team handbook/ }).first().dblclick();
  await page.keyboard.press('Control+A'); await page.keyboard.type('Handbook pinned X'); await page.keyboard.press('Enter');
  await page.waitForTimeout(300);
  chk('B-12 pinned row updates', /Handbook pinned X/.test((await row(page, 'e2e-conv-pinned-1').textContent()) || ''), await row(page, 'e2e-conv-pinned-1').textContent() || '');
  await page.getByRole('button', { name: /^Handbook pinned X/ }).first().dblclick();
  await page.keyboard.press('Control+A'); await page.keyboard.type('Pinned: team handbook'); await page.keyboard.press('Enter');
  await page.waitForTimeout(400);
  // U-22
  await gotoApp(page, '/chat/projects/rd91fsebti'); await page.waitForTimeout(1500);
  const none = await page.getByText('No conversations yet').count();
  const listed = await page.getByText('Alpha: kickoff notes').count();
  chk('U-22 project page lists chat', none === 0 && listed >= 1, `none=${none} listed=${listed}`);
  await snap(page, 'u22-project-page-1440-light');
  await gotoApp(page, '/chat/projects/rd9fv800i8'); await page.waitForTimeout(1500);
  await snap(page, 'v108-archived-project-1440-light');
});

for (const scheme of ['light', 'dark'] as const) {
  test.skip('A4 400px header U-13 ' + scheme, async ({ page }) => {
    await start(page, scheme, 400, 800);
    await gotoApp(page, '/chat/e2e-conv-project-alpha'); await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const h = document.querySelector('header') as HTMLElement;
      const hb = h.getBoundingClientRect();
      const mono = [...h.querySelectorAll('*')].filter((e) => /gpt-5/.test(e.textContent || '') && e.children.length === 0 && getComputedStyle(e).display !== 'none').map((e) => { const r = e.getBoundingClientRect(); return { h: Math.round(r.height), w: Math.round(r.width), vis: r.width > 0 }; });
      const btns = [...h.querySelectorAll('button')].filter((b) => b.getBoundingClientRect().width > 0).map((b) => (b.getAttribute('aria-label') || b.textContent || '').trim().slice(0, 30));
      return { headerH: Math.round(hb.height), mono, btns, scrollW: document.documentElement.scrollWidth, inner: innerWidth };
    });
    chk(`U-13 400 ${scheme}`, m.headerH <= 56 && m.scrollW <= m.inner && m.mono.every((x) => x.h < 24), JSON.stringify(m));
    await snap(page, `u13-header-400-${scheme}`);
    await page.getByRole('button', { name: 'Conversation actions' }).click();
    const items = await page.getByRole('menuitem').allInnerTexts();
    chk(`U-13 overflow has New chat ${scheme}`, items.some((i) => /New chat/.test(i)), items.join('|'));
    await snap(page, `u13-overflow-400-${scheme}`);
    await page.keyboard.press('Escape');
    // long title
    await gotoApp(page, '/chat/e2e-conv-long'); await page.waitForTimeout(1200);
    const sw = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    chk(`U-13 long conv no hscroll ${scheme}`, sw, '');
    await snap(page, `u13-long-400-${scheme}`);
  });
}


for (const scheme of ['dark', 'light'] as const) {
  test.skip('A5 U-14 artifacts ' + scheme, async ({ page }) => {
    await start(page, scheme);
    await gotoApp(page, '/chat/e2e-conv-artifacts'); await page.waitForTimeout(2000);
    await snap(page, `u14-inline-cards-1440-${scheme}`);
    for (const name of ['Meeting notes', 'Greeting card', 'Circle', 'Flow', 'fibonacci.py']) {
      await page.getByRole('button', { name, exact: true }).click(); await page.waitForTimeout(1500);
      const info = await page.evaluate(() => {
        const bg = (e: Element | null) => e ? getComputedStyle(e).backgroundColor : null;
        const body = bg(document.body);
        const dlg = document.querySelector('[role=dialog][aria-label*="rtifact"]');
        const pane = document.querySelector('aside:last-of-type, [data-artifact-pane]');
        const svg = document.querySelector('iframe');
        return { body, iframes: [...document.querySelectorAll('iframe')].map((f) => ({ bg: bg(f), cls: f.className.slice(0, 60) })), dlg: !!dlg };
      });
      chk(`U-14 ${name} ${scheme}`, true, JSON.stringify(info));
      await snap(page, `u14-pane-${name.replace(/\W+/g, '_')}-1440-${scheme}`);
    }
  });
}

const toasts = (page: Page) => page.locator('[data-sonner-toast]');
test.skip('A6 menu error toasts', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1200);
  for (const [label, pat, menu] of [['Pin', '**/huf.ai.project_api.pin_conversation*', /^Pin$/], ['Move to trash', '**/huf.ai.agent.chat.set_conversation_status*', /^Move to trash$/], ['Archive', '**/huf.ai.agent.chat.set_conversation_status*', /^Archive$/]] as const) {
    await page.route(pat, (r) => r.fulfill({ status: 417, contentType: 'application/json', body: JSON.stringify({ exc_type: 'ValidationError', _server_messages: JSON.stringify([JSON.stringify({ message: 'Server says no: ' + label })]) }) }));
    await row(page, 'e2e-conv-rich').click({ button: 'right' });
    await page.getByRole('menuitem', { name: menu }).click();
    await page.waitForTimeout(800);
    const t = await toasts(page).allInnerTexts();
    chk('menu error toast ' + label, t.some((x) => /Server says no/.test(x)), t.join(' || '));
    const still = await row(page, 'e2e-conv-rich').count();
    chk('row unchanged after failed ' + label, still === 1, '');
    if (label === 'Pin') await snap(page, 'menu-error-toast-1440-light');
    await page.unroute(pat);
    await page.waitForTimeout(500);
  }
  // Move to Project failure & remove from project
  await gotoApp(page, '/chat/e2e-conv-project-alpha'); await page.waitForTimeout(1000);
  await page.route('**/huf.ai.project_api.*', (r) => r.fulfill({ status: 417, contentType: 'application/json', body: JSON.stringify({ exc_type: 'ValidationError', _server_messages: JSON.stringify([JSON.stringify({ message: 'Project op blocked' })]) }) }));
  await row(page, 'e2e-conv-project-alpha').click({ button: 'right' });
  const its = await page.getByRole('menuitem').allInnerTexts();
  const rm = page.getByRole('menuitem', { name: /Remove from Project/ });
  if (await rm.count()) { await rm.click(); await page.waitForTimeout(800); const t = await toasts(page).allInnerTexts(); chk('menu error toast remove-from-project', t.some((x) => /Project op blocked/.test(x)), t.join('||') + ' items=' + its); }
  else chk('menu error toast remove-from-project', false, 'no item: ' + its.join('|'));
});

test.skip('A7 lifecycle', async ({ page }) => {
  await start(page);
  await page.goto('/huf/chat/new');
  for (const id of ['e2e-conv-failed', 'e2e-conv-rich', 'e2e-conv-yesterday']) await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: id, status: 'Active' });
  let dialogs = 0; page.on('dialog', (d) => { dialogs++; d.dismiss(); });
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1200);
  await row(page, 'e2e-conv-failed').click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'Move to trash' }).click();
  await page.waitForTimeout(700);
  const t = await toasts(page).allInnerTexts();
  chk('trash toast with Undo', t.some((x) => /Undo/.test(x)), t.join('||'));
  await snap(page, 'trash-undo-toast-1440-light');
  chk('row left rail', (await row(page, 'e2e-conv-failed').count()) === 0);
  await page.getByRole('button', { name: 'Undo' }).click(); await page.waitForTimeout(1200);
  chk('undo restores row', (await row(page, 'e2e-conv-failed').count()) === 1);
  // archive via rail menu then trash page
  await row(page, 'e2e-conv-failed').click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'Archive' }).click(); await page.waitForTimeout(800);
  const t2 = await toasts(page).allInnerTexts();
  chk('archive toast', t2.some((x) => /rchiv/.test(x)), t2.join('||'));
  await row(page, 'e2e-conv-rich').click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'Move to trash' }).click(); await page.waitForTimeout(800);
  await page.getByRole('link', { name: 'Trash', exact: true }).click(); await page.waitForTimeout(1500);
  await snap(page, 'trash-page-1440-light');
  fs.writeFileSync('/tmp/claude-1000/snap-trash.txt', await page.locator('main').ariaSnapshot());
  const body = await page.locator('body').innerText();
  chk('trash page lists trashed', /Rich markdown reply/.test(body) && /Trashed chat/.test(body), body.slice(0, 300).replace(/\n/g, ' / '));
  await page.getByRole('tab', { name: /Archived/ }).click().catch(() => {}); await page.waitForTimeout(800);
  const b2 = await page.locator('body').innerText();
  chk('archived tab lists archived', /Archived chat/.test(b2) && /Failed run/.test(b2), b2.slice(0, 300).replace(/\n/g, ' / '));
  await snap(page, 'trash-page-archived-tab-1440-light');
  await page.getByRole('tab', { name: /^Trash/ }).click().catch(() => {}); await page.waitForTimeout(500);
  // delete forever confirm
  const del = page.getByRole('button', { name: /Delete forever/ }).first();
  await del.click(); await page.waitForTimeout(500);
  const dlg = page.getByRole('alertdialog');
  chk('delete confirm in-page dialog', (await dlg.count()) === 1 && dialogs === 0, `dialogs=${dialogs}`);
  await snap(page, 'delete-confirm-1440-light');
  await dlg.getByRole('button', { name: /Cancel/ }).click(); await page.waitForTimeout(400);
  chk('cancel keeps row', (await page.locator('body').innerText()).includes('Trashed chat'));
  await del.click(); await dlg.getByRole('button', { name: /Delete/ }).last().click(); await page.waitForTimeout(1200);
  const t3 = await toasts(page).allInnerTexts();
  chk('delete forever result toast', true, t3.join('||'));
  await snap(page, 'delete-forever-result-1440-light');
  chk('dialog stays open after server error', (await dlg.count()) === 1, '');
  await dlg.getByRole('button', { name: /Cancel/ }).click(); await page.waitForTimeout(300);
  // restore from trash page
  await page.getByRole('button', { name: /Restore/ }).first().click(); await page.waitForTimeout(1200);
  const t4 = await toasts(page).allInnerTexts();
  chk('restore toast', t4.some((x) => /estored/.test(x)), t4.join('||'));
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1200);
  const n = await rows(page).count();
  chk('restored row back in rail', n >= 17, 'rows=' + n);
  await snap(page, 'after-restore-rail-1440-light');
});

test.skip('A8 keyboard + gestures', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(1500);
  const aside = page.locator('aside').first();
  const vis = async () => { const b = await page.locator('textarea').last().boundingBox(); return b && b.x > 450 ? 232 : 0; };
  const w0 = await vis();
  await page.keyboard.press('Control+b'); await page.waitForTimeout(500);
  const w1 = await vis(); chk('dbg', true, JSON.stringify(await page.evaluate(() => [...document.querySelectorAll('button')].filter((b) => /Collapse|Expand/.test(b.getAttribute('aria-label') || '')).map((b) => ({ l: b.getAttribute('aria-label'), r: b.getBoundingClientRect().toJSON(), vis: getComputedStyle(b).visibility }))))); await snap(page, 'ctrl-b-collapsed-1440-light');
  await page.locator('textarea').first().focus();
  await page.keyboard.press('Control+b'); await page.waitForTimeout(500);
  const w2 = await vis();
  chk('Ctrl+B toggle (from body then composer)', w0 > 100 && w1 < 20 && w2 > 100, `${w0}/${w1}/${w2}`);
  await page.keyboard.press('Control+b'); await page.waitForTimeout(500);
  const w3 = await vis();
  chk('Ctrl+B collapses again', w3 < 20, 'w=' + w3);
  // persists
  await page.reload(); await page.waitForTimeout(1500);
  chk('collapse persists reload', (await vis()) < 20, 'w=' + (await vis()));
  await snap(page, 'collapse-persist-reload-1440-light');
  // header rename while rail collapsed
  await page.getByRole('button', { name: /^Planning the product launch/ }).first().dblclick(); await page.waitForTimeout(500);
  await snap(page, 'dblclick-rename-collapsed-1440-light');
  const inputs = await page.locator('input:visible').count();
  chk('dblclick rename with collapsed rail shows an input', inputs > 0, 'inputs=' + inputs);
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  await page.keyboard.press('Control+b'); await page.waitForTimeout(500);
  chk('re-expanded', (await vis()) > 100);
  await page.reload(); await page.waitForTimeout(1200);
  chk('expanded persists reload', (await vis()) > 100);
  // Shift+F10
  const r = row(page, 'e2e-conv-populated'); await r.focus();
  await page.keyboard.press('Shift+F10'); await page.waitForTimeout(400);
  const n1 = await page.getByRole('menuitem').count();
  await snap(page, 'shift-f10-menu-1440-light');
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  const n2 = await page.getByRole('menuitem').count();
  chk('Shift+F10 opens menu, Esc closes', n1 >= 4 && n2 === 0, `${n1}/${n2}`);
  const foc = await page.evaluate(() => document.activeElement?.getAttribute('href') || document.activeElement?.tagName);
  chk('focus returns to row after Esc', /populated/.test(foc || ''), String(foc));
  await r.focus(); await page.keyboard.press('ContextMenu'); await page.waitForTimeout(400);
  chk('ContextMenu key opens menu', (await page.getByRole('menuitem').count()) >= 4);
  await page.keyboard.press('Escape');
  // F2 rename
  await r.focus(); await page.keyboard.press('F2'); await page.waitForTimeout(400);
  chk('F2 starts rename', (await page.locator('aside input:visible').count()) === 1);
  await page.keyboard.press('Escape');
  // "/" focus
  await page.locator('h1').first().click({ force: true }).catch(() => {});
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  await page.keyboard.press('/'); await page.waitForTimeout(300);
  chk('/ focuses composer', await page.evaluate(() => document.activeElement?.tagName === 'TEXTAREA'), '');
  const val = await page.locator('textarea').last().inputValue();
  chk('/ not typed into composer', val === '', JSON.stringify(val));
  await page.keyboard.type('hello/world');
  chk('/ inside field is typed', (await page.locator('textarea').last().inputValue()) === 'hello/world', '');
  await page.locator('textarea').last().fill('');
});

test.skip('A9 fullscreen esc', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-artifacts'); await page.waitForTimeout(1500);
  await page.getByRole('button', { name: 'Circle', exact: true }).click(); await page.waitForTimeout(1000);
  await page.getByRole('button', { name: 'Enter fullscreen' }).last().click(); await page.waitForTimeout(600);
  const info = await page.evaluate(() => [...document.querySelectorAll('button')].filter((b) => /Exit fullscreen/.test(b.textContent || '')).map((b) => ({ aria: b.getAttribute('aria-label'), text: (b.textContent || '').trim(), foc: document.activeElement === b })));
  chk('exit-fullscreen button aria-label attr', info.length > 0 && info.every((a) => a.aria === 'Exit fullscreen'), JSON.stringify(info));
  const st = async () => page.evaluate(() => ({ exit: [...document.querySelectorAll('button')].filter((b) => /Exit fullscreen/.test(b.textContent || '')).length, paneClose: [...document.querySelectorAll('button')].filter((b) => /^Close/.test(b.getAttribute('aria-label') || b.textContent || '')).length }));
  await page.mouse.move(700, 600); await page.evaluate(() => (document.activeElement as HTMLElement)?.blur()); await page.waitForTimeout(500);
  await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  chk('after Esc mouse-away+blurred', true, JSON.stringify(await st()));
  chk('state before', true, JSON.stringify(await st()));
  await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  chk('after Esc (focus on exit button)', true, JSON.stringify(await st()));
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  chk('after Esc (blurred)', true, JSON.stringify(await st()));
  await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  chk('after 2nd Esc (blurred)', true, JSON.stringify(await st()));
});

test.skip('A10 Esc matrix', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-artifacts'); await page.waitForTimeout(1500);
  const st = async () => page.evaluate(() => ({ exit: [...document.querySelectorAll('button')].filter((b) => /Exit fullscreen/.test(b.textContent || '')).length, paneClose: [...document.querySelectorAll('button')].filter((b) => /^Close/.test(b.getAttribute('aria-label') || b.textContent || '')).length }));
  const calm = async () => { await page.mouse.move(700, 600); await page.evaluate(() => (document.activeElement as HTMLElement)?.blur()); await page.waitForTimeout(400); };
  await page.getByRole('button', { name: 'Circle', exact: true }).click(); await page.waitForTimeout(1000);
  chk('pane open', true, JSON.stringify(await st()));
  await calm(); await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  const a = await st();
  chk('Esc closes pane (no fullscreen)', a.paneClose === 0, JSON.stringify(a));
  await page.getByRole('button', { name: 'Circle', exact: true }).click(); await page.waitForTimeout(1000);
  await page.getByRole('button', { name: 'Enter fullscreen' }).last().click(); await page.waitForTimeout(600);
  await calm(); await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  const b = await st();
  chk('Esc in pane fullscreen exits fullscreen first', b.exit === 0 && b.paneClose === 1, JSON.stringify(b));
  await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  const c = await st();
  chk('then Esc closes pane', c.paneClose === 0, JSON.stringify(c));
  // inline card fullscreen, no pane
  await page.getByRole('button', { name: 'Enter fullscreen' }).first().click(); await page.waitForTimeout(600);
  await calm(); const d0 = await st(); await page.keyboard.press('Escape'); await page.waitForTimeout(600);
  const d = await st();
  chk('Esc exits inline fullscreen (no pane open)', d0.exit === 1 && d.exit === 0, JSON.stringify([d0, d]));
});

test.skip('A11 slash focus', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(1500);
  await page.locator('body').click({ position: { x: 700, y: 400 } });
  await page.keyboard.press('/'); await page.waitForTimeout(300);
  chk('/ focuses composer (body focus)', await page.evaluate(() => document.activeElement?.tagName === 'TEXTAREA'), '');
  chk('/ char not inserted', (await page.locator('textarea').last().inputValue()) === '', '');
  await page.keyboard.type('a/b');
  chk('/ typed inside composer', (await page.locator('textarea').last().inputValue()) === 'a/b', '');
  await page.keyboard.press('Control+a'); await page.keyboard.press('Delete');
  // after rail row focus
  await row(page, 'e2e-conv-populated').focus();
  await page.keyboard.press('/'); await page.waitForTimeout(300);
  chk('/ from rail row focus', await page.evaluate(() => document.activeElement?.tagName === 'TEXTAREA'), String(await page.evaluate(() => document.activeElement?.tagName)));
  // with menu open: no
  await page.locator('textarea').last().blur();
  await page.getByRole('button', { name: 'Conversation actions' }).click();
  await page.keyboard.press('/'); await page.waitForTimeout(300);
  chk('/ ignored while menu open', await page.evaluate(() => document.activeElement?.tagName !== 'TEXTAREA'), '');
  await page.keyboard.press('Escape');
  // new chat route + hub
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1000);
  await page.locator('body').click({ position: { x: 700, y: 300 } });
  await page.keyboard.press('/'); await page.waitForTimeout(300);
  chk('/ on /chat/new focuses composer', await page.evaluate(() => document.activeElement?.tagName === 'TEXTAREA'), '');
});

test.skip('A12 slash after row gestures', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(1500);
  const r = row(page, 'e2e-conv-populated');
  const slash = async () => { await page.evaluate(() => (document.activeElement as HTMLElement)?.blur()); await page.keyboard.press('/'); await page.waitForTimeout(300); return page.evaluate(() => document.activeElement?.tagName); };
  await r.focus(); await page.keyboard.press('ContextMenu'); await page.waitForTimeout(400); await page.keyboard.press('Escape'); await page.waitForTimeout(400);
  chk('slash after ctx menu esc', (await slash()) === 'TEXTAREA', await page.evaluate(() => document.querySelectorAll('[role=menu]').length + ' menus'));
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  await r.focus(); await page.keyboard.press('F2'); await page.waitForTimeout(400); await page.keyboard.press('Escape'); await page.waitForTimeout(400);
  const tag = await slash();
  chk('slash after F2+Esc', tag === 'TEXTAREA', tag + ' inputs=' + await page.locator('input:visible').count());
});

for (const scheme of ['light', 'dark'] as const) {
  test.skip('A13 mobile drawer + sheet ' + scheme, async ({ page }) => {
    await start(page, scheme, 400, 800);
    await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(1500);
    const opener = page.getByRole('button', { name: /Expand sidebar|Open sidebar|conversation/i }).first();
    const openerName = await opener.getAttribute('aria-label') || await opener.textContent();
    await opener.focus(); await opener.click(); await page.waitForTimeout(600);
    const dlg = page.getByRole('dialog', { name: 'Conversations' });
    chk(`drawer is dialog ${scheme}`, (await dlg.count()) === 1, 'opener=' + openerName);
    await snap(page, `drawer-open-400-${scheme}`);
    const box = await dlg.boundingBox();
    chk(`drawer width <= 85% ${scheme}`, !!box && box.width <= 400 * 0.86, JSON.stringify(box));
    // focus trap: tab 40 times, stay inside
    let outside = 0;
    for (let i = 0; i < 40; i++) { await page.keyboard.press('Tab'); if (!(await page.evaluate(() => !!document.activeElement?.closest('[role=dialog]')))) outside++; }
    chk(`drawer focus trap ${scheme}`, outside === 0, 'outside=' + outside);
    for (let i = 0; i < 12; i++) { await page.keyboard.press('Shift+Tab'); if (!(await page.evaluate(() => !!document.activeElement?.closest('[role=dialog]')))) outside++; }
    chk(`drawer focus trap shift ${scheme}`, outside === 0, 'outside=' + outside);
    // Esc closes + focus return
    await page.keyboard.press('Escape'); await page.waitForTimeout(500);
    chk(`drawer Esc closes ${scheme}`, (await page.getByRole('dialog', { name: 'Conversations' }).count()) === 0);
    const f1 = await page.evaluate(() => (document.activeElement?.getAttribute('aria-label') || document.activeElement?.tagName));
    chk(`drawer focus returns to opener ${scheme}`, f1 === (await opener.getAttribute('aria-label')), String(f1));
    // backdrop
    await opener.click(); await page.waitForTimeout(500);
    await page.mouse.click(390, 400); await page.waitForTimeout(500);
    chk(`drawer backdrop closes ${scheme}`, (await page.getByRole('dialog', { name: 'Conversations' }).count()) === 0);
    // row tap navigates + closes
    await opener.click(); await page.waitForTimeout(500);
    await row(page, 'e2e-conv-long').click(); await page.waitForTimeout(1200);
    chk(`drawer row tap navigates+closes ${scheme}`, /e2e-conv-long/.test(page.url()) && (await page.getByRole('dialog', { name: 'Conversations' }).count()) === 0, page.url());
    // sheet
    await gotoApp(page, '/chat/e2e-conv-artifacts'); await page.waitForTimeout(1800);
    const chip = page.getByRole('button', { name: 'Meeting notes', exact: true });
    await chip.scrollIntoViewIfNeeded(); await chip.focus(); await chip.click(); await page.waitForTimeout(1000);
    const sheet = page.getByRole('dialog', { name: /Artifact preview/ });
    const sb = await sheet.boundingBox();
    chk(`artifact sheet full-screen ${scheme}`, !!sb && sb.width >= 399 && sb.height >= 790, JSON.stringify(sb));
    await snap(page, `artifact-sheet-400-${scheme}`);
    const hs = await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    chk(`sheet no hscroll ${scheme}`, hs);
    let o2 = 0;
    for (let i = 0; i < 25; i++) { await page.keyboard.press('Tab'); if (!(await page.evaluate(() => !!document.activeElement?.closest('[role=dialog]')))) o2++; }
    chk(`sheet focus trap ${scheme}`, o2 === 0, 'outside=' + o2);
    await page.mouse.move(200, 400); await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
    await page.keyboard.press('Escape'); await page.waitForTimeout(600);
    const escClosed = (await page.getByRole('dialog', { name: /Artifact preview/ }).count()) === 0;
    chk(`sheet Esc closes ${scheme}`, escClosed);
    if (!escClosed) await page.getByRole('button', { name: /^Close/ }).last().click();
    await page.waitForTimeout(500);
    chk(`sheet closed via X ${scheme}`, (await page.getByRole('dialog', { name: /Artifact preview/ }).count()) === 0);
    const f2 = await page.evaluate(() => document.activeElement?.textContent?.trim().slice(0, 30));
    chk(`sheet focus returns to chip ${scheme}`, /Meeting notes/.test(f2 || ''), String(f2));
    // header toggle for artifacts
    const tog = page.getByRole('button', { name: /artifact/i });
    chk(`header artifact toggle exists at 400 ${scheme}`, (await tog.count()) > 0, String(await tog.count()));
    await snap(page, `after-sheet-400-${scheme}`);
  });
}

for (const [scheme, w] of [['light', 1440], ['dark', 400]] as const) {
  test.skip('A14 not-found, banner, header archive ' + scheme + w, async ({ page }) => {
    await start(page, scheme, w, 900);
    await gotoApp(page, '/chat/does-not-exist-0000'); await page.waitForTimeout(1500);
    const body = await page.locator('body').innerText();
    chk(`not-found state ${scheme}${w}`, /not found/i.test(body), body.replace(/\n/g, ' / ').slice(0, 200));
    await snap(page, `not-found-${w}-${scheme}`);
    const back = page.getByRole('link', { name: /Back to new chat/i });
    chk(`not-found back link ${scheme}${w}`, (await back.count()) === 1);
    // another user's conversation (permission)
    await gotoApp(page, '/chat/e2e-conv-trashed'); await page.waitForTimeout(1500);
    const b2 = await page.locator('body').innerText();
    chk(`trashed banner ${scheme}${w}`, /trash/i.test(b2) && (await page.getByRole('button', { name: /Restore/ }).count()) >= 1, b2.replace(/\n/g, ' / ').slice(0, 220));
    await snap(page, `trashed-banner-${w}-${scheme}`);
    const composerEnabled = await page.locator('textarea').last().isEnabled().catch(() => null);
    chk(`trashed chat composer state ${scheme}${w}`, true, 'enabled=' + composerEnabled);
    await page.getByRole('button', { name: /Restore/ }).first().click(); await page.waitForTimeout(1200);
    const t = await toasts(page).allInnerTexts();
    chk(`banner restore ${scheme}${w}`, (await page.getByRole('button', { name: /Restore/ }).count()) === 0, t.join('||'));
    await snap(page, `after-banner-restore-${w}-${scheme}`);
    // put back
    await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: 'e2e-conv-trashed', status: 'Trashed' });
    await gotoApp(page, '/chat/e2e-conv-archived'); await page.waitForTimeout(1500);
    const b3 = await page.locator('body').innerText();
    chk(`archived banner ${scheme}${w}`, /archiv/i.test(b3) && (await page.getByRole('button', { name: /Restore/ }).count()) >= 1, b3.replace(/\n/g, ' / ').slice(0, 200));
    await snap(page, `archived-banner-${w}-${scheme}`);
    // header archive / trash on an active chat
    await gotoApp(page, '/chat/e2e-conv-hub'); await page.waitForTimeout(1200);
    await page.getByRole('button', { name: 'Conversation actions' }).click();
    await page.getByRole('menuitem', { name: 'Archive' }).click(); await page.waitForTimeout(1500);
    chk(`header archive leaves chat ${scheme}${w}`, /\/chat\/new/.test(page.url()), page.url());
    await snap(page, `header-archive-result-${w}-${scheme}`);
    await gotoApp(page, '/chat/e2e-conv-hub'); await page.waitForTimeout(1200);
    chk(`archived hub shows banner ${scheme}${w}`, (await page.getByRole('button', { name: /Restore/ }).count()) >= 1);
    await page.getByRole('button', { name: /Restore/ }).first().click(); await page.waitForTimeout(1000);
    await page.getByRole('button', { name: 'Conversation actions' }).click();
    await page.getByRole('menuitem', { name: /Move to trash/ }).click(); await page.waitForTimeout(1000);
    const t2 = await toasts(page).allInnerTexts();
    chk(`header trash toast+undo ${scheme}${w}`, t2.some((x) => /Undo/.test(x)) && /\/chat\/new/.test(page.url()), t2.join('||') + page.url());
    await page.getByRole('button', { name: 'Undo' }).click().catch(() => {}); await page.waitForTimeout(1000);
    await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: 'e2e-conv-hub', status: 'Active' });
    await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: 'e2e-conv-archived', status: 'Archived' });
  });
}

for (const scheme of ['light', 'dark'] as const) {
  test.skip('A15 hub + restore + project states ' + scheme, async ({ page }) => {
    await start(page, scheme);
    await page.goto('/huf'); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(1200);
    const names = await page.getByRole('button', { name: /Send message|New chat/ }).evaluateAll((els) => els.map((e) => e.getAttribute('aria-label')));
    chk(`Hub send button named ${scheme}`, names.includes('Send message'), JSON.stringify(names));
    await snap(page, `hub-home-1440-${scheme}`);
    const box = page.locator('textarea').first();
    await box.fill('review hub restore ' + scheme); await page.getByRole('button', { name: 'Send message' }).click();
    await page.waitForTimeout(3500);
    await snap(page, `hub-conversation-1440-${scheme}`);
    const names2 = await page.getByRole('button').evaluateAll((els) => els.map((e) => e.getAttribute('aria-label')).filter(Boolean));
    chk(`Hub conv buttons named ${scheme}`, names2.includes('Send message') && names2.includes('New chat'), JSON.stringify(names2.slice(0, 12)));
    const ls = await page.evaluate(() => localStorage.getItem('huf-hub-last-conversation'));
    chk(`Hub last conv stored ${scheme}`, !!ls, String(ls));
    await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2500);
    const txt = await page.locator('body').innerText();
    chk(`Hub reload restores transcript ${scheme}`, txt.includes('review hub restore ' + scheme), txt.slice(0, 120).replace(/\n/g, ' / '));
    await snap(page, `hub-after-reload-1440-${scheme}`);
    await page.getByRole('button', { name: 'New chat' }).first().click(); await page.waitForTimeout(800);
    chk(`Hub New chat clears key ${scheme}`, (await page.evaluate(() => localStorage.getItem('huf-hub-last-conversation'))) === null);
    await page.reload(); await page.waitForTimeout(1500);
    chk(`Hub reload after New chat is blank ${scheme}`, !(await page.locator('body').innerText()).includes('review hub restore'));
    // V1-13b
    await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(1200);
    await gotoApp(page, '/chat'); await page.waitForTimeout(1500);
    chk(`bare /chat restores ${scheme}`, /e2e-conv-populated/.test(page.url()), page.url());
    await gotoApp(page, '/chat/new'); await page.waitForTimeout(800);
    chk(`/chat/new stays blank ${scheme}`, /chat\/new$/.test(page.url()), page.url());
    await gotoApp(page, '/chat?agent=E2E Tools Agent'); await page.waitForTimeout(1000);
    chk(`/chat?agent stays ${scheme}`, !/e2e-conv-populated/.test(page.url()), page.url());
    await gotoApp(page, '/chat/e2e-conv-archived'); await page.waitForTimeout(800);
    await gotoApp(page, '/chat'); await page.waitForTimeout(1500);
    chk(`bare /chat with archived last: no restore loop ${scheme}`, true, page.url());
    await gotoApp(page, '/chat/does-not-exist-0000'); await page.waitForTimeout(800);
    await gotoApp(page, '/chat'); await page.waitForTimeout(1500);
    const ll = await page.evaluate(() => localStorage.getItem('huf.chat.last-conversation'));
    chk(`not-found clears last ${scheme}`, ll !== 'does-not-exist-0000', 'last=' + ll + ' url=' + page.url());
    // V1-08
    await gotoApp(page, '/chat/projects/nope-123'); await page.waitForTimeout(1500);
    chk(`unknown project not-found ${scheme}`, /not found/i.test(await page.locator('body').innerText()), '');
    await snap(page, `project-not-found-1440-${scheme}`);
    await gotoApp(page, '/chat/projects/rd9fv800i8'); await page.waitForTimeout(1500);
    const bt = await page.locator('body').innerText();
    const newChat = page.getByRole('button', { name: /New chat/ }).first();
    chk(`archived project badge ${scheme}`, /Archived/.test(bt), bt.replace(/\n/g, ' / ').slice(0, 200));
    const dis = await page.locator('button:has-text("New chat"):visible, a:has-text("New chat"):visible').evaluateAll((els) => els.map((e) => (e as HTMLButtonElement).disabled || e.getAttribute('aria-disabled')));
    chk(`archived project New chat disabled ${scheme}`, dis.length > 0 && dis.every(Boolean), JSON.stringify(dis));
    await snap(page, `archived-project-1440-${scheme}`);
    await gotoApp(page, '/chat/projects'); await page.waitForTimeout(1500);
    await snap(page, `projects-list-1440-${scheme}`);
    // U-27
    const nav = await page.locator('aside').first().innerText();
    chk(`U-27 rail says Hub ${scheme}`, /\bHub\b/.test(nav) && !/Dashboard/.test(nav), nav.split('\n').slice(0, 4).join('|'));
  });
}

test.skip('A16 V4-18 titles + switcher + roving', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/new?agent=E2E Streaming Agent'); await page.waitForTimeout(1200);
  const msg = 'Snippet probe zebra ' + Date.now().toString().slice(-4);
  await page.locator('textarea').last().fill(msg);
  await page.getByRole('button', { name: 'Send message' }).click();
  await page.waitForTimeout(500);
  await page.waitForURL(/\/chat\/[a-z0-9]{6,}$/, { timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(500);
  const id = page.url().split('/').pop()!;
  const rowTxt = await row(page, id).textContent().catch(() => null);
  const hdr = await page.locator('h1').first().textContent();
  chk('V4-18 placeholder row shows snippet', /Snippet probe zebra/.test(rowTxt || ''), `row=${rowTxt} h1=${hdr} id=${id}`);
  await page.waitForTimeout(3000);
  await snap(page, 'v418-snippet-title-1440-light');
  const rowTxt2 = await row(page, id).textContent().catch(() => null);
  chk('V4-18 later title', true, `row=${rowTxt2}`);
  // second chat: empty placeholder -> New chat label?
  const txts = await rows(page).evaluateAll((els) => els.map((e) => (e.textContent || '').replace(/\s+/g, ' ').trim()));
  chk('V4-18 rail titles distinct', new Set(txts).size === txts.length, `n=${txts.length} uniq=${new Set(txts).size}`);
  // switcher keyboard
  const sw = page.getByRole('button', { name: /E2E Streaming Agent/ }).first();
  await sw.click(); await page.waitForTimeout(500);
  await snap(page, 'switcher-open-1440-light');
  const combo = await page.getByRole('combobox').count();
  const listbox = await page.getByRole('listbox').count();
  chk('switcher combobox+listbox', combo >= 1 && listbox >= 1, `combo=${combo} listbox=${listbox}`);
  await page.keyboard.type('tools'); await page.waitForTimeout(300);
  const opts = await page.getByRole('option').allInnerTexts();
  chk('switcher filter', opts.length >= 1 && opts.every((o) => /tools/i.test(o)), opts.join('|'));
  await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter'); await page.waitForTimeout(1200);
  chk('switcher ArrowDown+Enter selects', /agent=E2E(%20|\+| )Tools/.test(page.url()), page.url());
  await page.getByRole('button', { name: /E2E Tools Agent/ }).first().click(); await page.waitForTimeout(400);
  await page.keyboard.type('zzzqq'); await page.waitForTimeout(300);
  const emp = await page.getByRole('listbox').innerText().catch(async () => await page.locator('body').innerText());
  chk('switcher empty text', /No agents match "zzzqq"/.test(await page.locator('body').innerText()), '');
  await snap(page, 'switcher-nomatch-1440-light');
  await page.keyboard.press('Escape'); await page.waitForTimeout(300);
  chk('switcher Esc closes', (await page.getByRole('listbox').count()) === 0);
  await page.keyboard.press('Escape');
  await page.keyboard.press('Control+a').catch(() => {});
  // Home/End/ArrowUp
  await page.getByRole('button', { name: /E2E Tools Agent/ }).first().click(); await page.waitForTimeout(400);
  await page.keyboard.press('End'); await page.keyboard.press('ArrowUp'); await page.keyboard.press('Home');
  const act = await page.evaluate(() => document.querySelector('[role=option][aria-selected=true], [role=option][data-active=true], [role=option][data-selected=true]')?.textContent);
  chk('switcher Home/End navigation active option', !!act, String(act));
  await page.keyboard.press('Escape');
  // roving tabindex
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(1500);
  const tabInfo = await page.evaluate(() => {
    const rowsEls = [...document.querySelectorAll('aside a[href*="/chat/e2e-conv"]')];
    return { rows: rowsEls.length, tabbable: rowsEls.filter((e) => (e as HTMLElement).tabIndex >= 0).length, nested: rowsEls.reduce((n, e) => n + e.querySelectorAll('[role=button],[tabindex="0"]').length, 0) };
  });
  chk('V4-09 rows tabbable count', tabInfo.nested === 0, JSON.stringify(tabInfo));
  // count tab stops before composer
  await page.locator('body').click({ position: { x: 800, y: 300 } });
  await page.keyboard.press('Tab');
  const first = await page.evaluate(() => (document.activeElement?.textContent || '').trim().slice(0, 40));
  chk('V4-09 skip link is first Tab stop', /Skip to conversation/.test(first), first);
  await snap(page, 'skip-link-focused-1440-light');
  await page.keyboard.press('Enter'); await page.waitForTimeout(300);
  const after = await page.evaluate(() => ({ id: document.activeElement?.id, tag: document.activeElement?.tagName }));
  chk('V4-09 skip link moves focus to main content', after.id === 'chat-main-content' || after.tag === 'TEXTAREA', JSON.stringify(after));
  let stops = 0;
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  await page.locator('body').click({ position: { x: 800, y: 300 } });
  for (let i = 0; i < 60; i++) { await page.keyboard.press('Tab'); stops++; if (await page.evaluate(() => document.activeElement?.tagName === 'TEXTAREA')) break; }
  chk('V4-09 tab stops to reach composer', stops < 25, 'stops=' + stops + ' (baseline 34)');
  // arrow keys between rows
  const r1 = row(page, 'e2e-conv-empty'); await r1.focus(); await page.keyboard.press('ArrowDown');
  const f = await page.evaluate(() => document.activeElement?.getAttribute('href'));
  chk('V4-09 ArrowDown moves to next row', !!f && !/empty/.test(f), String(f));
  await page.keyboard.press('ArrowUp');
  const f2 = await page.evaluate(() => document.activeElement?.getAttribute('href'));
  chk('V4-09 ArrowUp back', /empty/.test(f2 || ''), String(f2));
  // roving: Tab from rail exits to next region not next row
  await r1.focus(); await page.keyboard.press('Tab');
  const nx = await page.evaluate(() => document.activeElement?.getAttribute('href') || document.activeElement?.textContent?.slice(0, 30));
  chk('V4-09 Tab leaves rail list in one stop', !/e2e-conv/.test(String(nx)), String(nx));
});

test.skip('A17 skip link + dups + landmarks', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(1500);
  const txts = await rows(page).evaluateAll((els) => els.map((e) => (e.textContent || '').replace(/\s+/g, ' ').trim()));
  const d = txts.filter((t, i) => txts.indexOf(t) !== i);
  chk('dup rail rows', true, JSON.stringify(d));
  await page.keyboard.press('Tab');
  const first = await page.evaluate(() => (document.activeElement?.textContent || '').trim().slice(0, 40));
  chk('V4-09 skip link first Tab stop', /Skip to conversation/.test(first), first);
  await snap(page, 'skip-link-focused-1440-light');
  await page.keyboard.press('Enter'); await page.waitForTimeout(300);
  const after = await page.evaluate(() => ({ id: document.activeElement?.id, tag: document.activeElement?.tagName }));
  chk('V4-09 skip moves focus to #chat-main-content', after.id === 'chat-main-content', JSON.stringify(after));
  const lm = await page.evaluate(() => ({ mains: document.querySelectorAll('main,[role=main]').length, h1: [...document.querySelectorAll('h1')].map((h) => h.textContent), asideInMain: !!document.querySelector('main aside'), nav: document.querySelectorAll('nav').length, hasId: !!document.getElementById('chat-main-content'), tabindex: document.getElementById('chat-main-content')?.getAttribute('tabindex') }));
  chk('V4-14 landmarks /chat/new', lm.mains === 1 && lm.h1.length === 1, JSON.stringify(lm));
  for (const u of ['/chat/e2e-conv-populated', '/chat/projects', '/chat/trash', '/chat/scheduled', '/chat/artifacts', '/chat/projects/rd91fsebti']) {
    await gotoApp(page, u); await page.waitForTimeout(1200);
    const l = await page.evaluate(() => ({ mains: document.querySelectorAll('main,[role=main]').length, h1: [...document.querySelectorAll('h1')].map((h) => (h.textContent || '').trim()) }));
    chk('V4-14 ' + u, l.mains === 1 && l.h1.length === 1, JSON.stringify(l));
  }
  await page.goto('/huf'); await page.waitForTimeout(1500);
  const l2 = await page.evaluate(() => ({ mains: document.querySelectorAll('main,[role=main]').length, h1: [...document.querySelectorAll('h1')].map((h) => (h.textContent || '').trim()) }));
  chk('V4-14 hub', l2.mains === 1 && l2.h1.length === 1, JSON.stringify(l2));
  for (const u of ['/dashboard', '/agents', '/settings']) {
    await page.goto('/huf' + u); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(1200);
    const l3 = await page.evaluate(() => ({ mains: document.querySelectorAll('main,[role=main]').length, h1: [...document.querySelectorAll('h1')].map((h) => (h.textContent || '').trim()) }));
    chk('V4-14 non-chat ' + u, l3.mains === 1, JSON.stringify(l3) + ' ' + page.url());
  }
});

test.skip('A18 first tab', async ({ page }) => {
  await start(page);
  await gotoApp(page, '/chat/e2e-conv-populated'); await page.waitForTimeout(1500);
  const seq: string[] = [];
  for (let i = 0; i < 5; i++) { await page.keyboard.press('Tab'); seq.push(await page.evaluate(() => (document.activeElement?.getAttribute('aria-label') || document.activeElement?.textContent || document.activeElement?.tagName || '').trim().slice(0, 40))); }
  chk('tab sequence', true, JSON.stringify(seq));
  for (let i = 0; i < 40 && !/^Skip to conversation$/.test((await page.evaluate(() => document.activeElement?.textContent?.trim() || ''))); i++) await page.keyboard.press('Shift+Tab');
  const at = await page.evaluate(() => document.activeElement?.textContent?.trim().slice(0, 30));
  await snap(page, 'skip-link-focused-1440-light');
  await page.keyboard.press('Enter'); await page.waitForTimeout(300);
  const after = await page.evaluate(() => ({ id: document.activeElement?.id, tag: document.activeElement?.tagName }));
  chk('skip link activates -> #chat-main-content', after.id === 'chat-main-content', at + ' ' + JSON.stringify(after));
});

async function axeRun(page: Page) {
  await page.addScriptTag({ path: AXE }).catch(() => {});
  return page.evaluate(async () => {
    const r = await (window as any).axe.run(document, { resultTypes: ['violations'] });
    return r.violations.map((v: any) => ({ id: v.id, impact: v.impact, n: v.nodes.length, sample: v.nodes[0]?.target?.join(' ').slice(0, 80), ratios: v.id === 'color-contrast' ? v.nodes.slice(0, 40).map((n: any) => (n.any[0]?.data?.contrastRatio ?? 0)) : undefined, fg: v.id === 'color-contrast' ? v.nodes.slice(0, 3).map((n: any) => n.any[0]?.data?.fgColor + '/' + n.any[0]?.data?.bgColor) : undefined }));
  });
}
const OLD: Record<string, string> = { light: ':root,:root[data-theme]{--steel:#6E6E73 !important;--steel-soft:#98989D !important}', dark: ':root,:root[data-theme]{--steel-soft:#636366 !important}' };
for (const scheme of ['light', 'dark'] as const) {
  test.skip('A19 axe + contrast ' + scheme, async ({ page }) => {
    test.setTimeout(240000);
    await start(page, scheme);
    const pages = [['chat-new', '/huf/chat/new'], ['chat-populated', '/huf/chat/e2e-conv-populated'], ['chat-rich', '/huf/chat/e2e-conv-rich'], ['chat-project', '/huf/chat/projects/rd91fsebti'], ['chat-trash', '/huf/chat/trash'], ['hub', '/huf'], ['non-chat-agents', '/huf/agents'], ['non-chat-dashboard', '/huf/dashboard'], ['non-chat-settings', '/huf/settings']];
    for (const [name, url] of pages) {
      await page.goto(url); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(1500);
      const v = await axeRun(page);
      const cc = v.find((x: any) => x.id === 'color-contrast');
      const sev = v.filter((x: any) => ['serious', 'critical'].includes(x.impact)).map((x: any) => `${x.id}x${x.n}`);
      const minr = cc ? Math.min(...cc.ratios) : null;
      // old tokens
      const h = await page.addStyleTag({ content: OLD[scheme] });
      await page.waitForTimeout(300);
      const vo = await axeRun(page);
      const cco = vo.find((x: any) => x.id === 'color-contrast');
      await h.evaluate((e) => e.remove());
      chk(`axe ${name} ${scheme}`, true, JSON.stringify({ serious: sev, ccNow: cc?.n ?? 0, ccMin: minr, ccOldTokens: cco?.n ?? 0, ccFg: cc?.fg }));
      fs.writeFileSync(`/tmp/claude-1000/axe-${name}-${scheme}.json`, JSON.stringify({ v, vo }, null, 1));
      if (name.startsWith('non-chat') || name === 'chat-new') await snap(page, `contrast-${name}-1440-${scheme}`);
    }
  });
}

for (const [user, scheme] of [['Administrator', 'light'], ['Administrator', 'dark'], [FULL_USER, 'light']] as const) {
  test.skip('A20 B-01b provider key ' + user + scheme, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 }); await setScheme(page, scheme);
    await login(page, user, user === 'Administrator' ? PW : PASSWORD);
    const tag = user === 'Administrator' ? 'admin' : 'full';
    await page.goto('/huf'); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(1200);
    const hubInput = page.locator('textarea').first();
    if (await hubInput.count()) {
      await hubInput.fill('hello provider'); await page.getByRole('button', { name: 'Send message' }).click(); await page.waitForTimeout(5000);
      const t = await page.locator('body').innerText();
      chk(`B-01b Hub no raw error ${tag}${scheme}`, !/Password not found/.test(t), t.replace(/\n/g, ' / ').slice(0, 260));
      chk(`B-01b Hub actionable ${tag}${scheme}`, /provider key/i.test(t), '');
      await snap(page, `b01b-hub-${tag}-${scheme}`);
    } else chk('B-01b Hub reachable ' + tag, false, page.url());
    await gotoApp(page, '/chat/new?agent=E2E Streaming Agent'); await page.waitForTimeout(2500);
    const pre = await page.locator('body').innerText();
    chk(`B-01b chat banner before send ${tag}${scheme}`, /provider key/i.test(pre), pre.replace(/\n/g, ' / ').slice(-200));
    await snap(page, `b01b-chat-prebanner-${tag}-${scheme}`);
    await page.locator('textarea').last().fill('hello provider2'); await page.getByRole('button', { name: 'Send message' }).click(); await page.waitForTimeout(5000);
    const t2 = await page.locator('body').innerText();
    chk(`B-01b chat after send ${tag}${scheme}`, !/Password not found/.test(t2) && /provider key/i.test(t2), t2.replace(/\n/g, ' / ').slice(-300));
    const link = await page.getByRole('link', { name: /Add a provider key/ }).count();
    chk(`B-01b add-key link ${tag}${scheme}`, user === 'Administrator' ? link >= 1 : link === 0 && /Ask your admin/i.test(t2), `link=${link}`);
    await snap(page, `b01b-chat-after-send-${tag}-${scheme}`);
    // non-stream agent (queue path)
    await gotoApp(page, '/chat/new?agent=E2E Assistant'); await page.waitForTimeout(2000);
    await page.locator('textarea').last().fill('hello provider3'); await page.getByRole('button', { name: 'Send message' }).click(); await page.waitForTimeout(6000);
    const t3 = await page.locator('body').innerText();
    chk(`B-01b non-stream agent ${tag}${scheme}`, !/Password not found/.test(t3), t3.replace(/\n/g, ' / ').slice(-260));
    await snap(page, `b01b-chat-nonstream-${tag}-${scheme}`);
  });
}

test.skip('A21 provider status api', async ({ page }) => {
  await start(page);
  await page.goto('/huf/chat/new');
  const r = await page.evaluate(async () => { const x = await fetch('/api/method/huf.ai.hub_api.get_provider_status'); return (await x.json()).message?.filter((p: any) => /OpenAI|Google/.test(p.name)); });
  chk('provider status', true, JSON.stringify(r));
  const reqs: string[] = [];
  page.on('response', (res) => { if (/get_provider_status|frappe.client.get\?|get_value/.test(res.url())) reqs.push(res.status() + ' ' + res.url().slice(-80)); });
  await gotoApp(page, '/chat/new?agent=E2E Streaming Agent'); await page.waitForTimeout(4000);
  chk('banner', /Add a provider key|has no API key/.test(await page.locator('body').innerText()), '');
  chk('requests', true, JSON.stringify(reqs));
});

test.skip('A22 list requests', async ({ page }) => {
  await start(page);
  const reqs: string[] = [];
  page.on('request', (r) => { if (/\/api\//.test(r.url())) reqs.push(r.method() + ' ' + r.url().replace(/^.*\/api\//, '').slice(0, 130)); });
  await gotoApp(page, '/chat/new'); await page.waitForTimeout(2500);
  await gotoApp(page, '/chat/projects'); await page.waitForTimeout(2000);
  await gotoApp(page, '/chat/projects/rd91fsebti'); await page.waitForTimeout(2000);
  chk('reqs', true, JSON.stringify([...new Set(reqs)]));
});

const fail500 = (r: any) => r.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ exc_type: 'ValidationError', exception: 'boom', _server_messages: JSON.stringify([JSON.stringify({ message: 'Simulated outage' })]) }) });
for (const scheme of ['light', 'dark'] as const) {
  test.skip('A23 V1-10 retries ' + scheme, async ({ page }) => {
    await start(page, scheme);
    // rail recents
    await page.route('**/api/resource/Agent%20Conversation?*', fail500);
    await gotoApp(page, '/chat/new'); await page.waitForTimeout(2500);
    const bt = await page.locator('aside').first().innerText();
    const retry = page.locator('aside').getByRole('button', { name: /Retry|Try again/ });
    chk(`rail error + Retry ${scheme}`, (await retry.count()) >= 1, bt.replace(/\n/g, ' / ').slice(0, 200));
    await snap(page, `v110-rail-error-1440-${scheme}`);
    await page.unroute('**/api/resource/Agent%20Conversation?*');
    await retry.first().click(); await page.waitForTimeout(2000);
    chk(`rail Retry recovers ${scheme}`, (await rows(page).count()) >= 10, 'rows=' + await rows(page).count());
    // projects list
    await page.route('**/huf.ai.project_api.list_projects*', fail500);
    await gotoApp(page, '/chat/projects'); await page.waitForTimeout(2000);
    const pt = await page.locator('body').innerText();
    chk(`projects error not 'No projects yet' ${scheme}`, !/No projects yet/.test(pt) && /Retry|Try again/.test(pt), pt.replace(/\n/g, ' / ').slice(0, 200));
    await snap(page, `v110-projects-error-1440-${scheme}`);
    await page.unroute('**/huf.ai.project_api.list_projects*');
    await page.getByRole('button', { name: /Retry|Try again/ }).first().click(); await page.waitForTimeout(1500);
    chk(`projects Retry recovers ${scheme}`, /E2E Alpha Project/.test(await page.locator('body').innerText()));
    // project page
    await page.route('**/huf.ai.project_api.get_pinned_conversations*', fail500);
    await page.route('**/api/resource/Agent%20Conversation?*', fail500);
    await gotoApp(page, '/chat/projects/rd91fsebti'); await page.waitForTimeout(2500);
    const ppt = await page.locator('body').innerText();
    chk(`project page chat-list error + Retry ${scheme}`, /Retry|Try again/.test(ppt) && !/No conversations yet/.test(ppt), ppt.replace(/\n/g, ' / ').slice(0, 260));
    await snap(page, `v110-project-page-error-1440-${scheme}`);
    await page.unroute('**/huf.ai.project_api.get_pinned_conversations*'); await page.unroute('**/api/resource/Agent%20Conversation?*');
    await page.route('**/huf.ai.project_api.get_project*', fail500);
    await gotoApp(page, '/chat/projects/rd91fsebti'); await page.waitForTimeout(2000);
    const p2 = await page.locator('body').innerText();
    chk(`project load error (not not-found) ${scheme}`, /Retry|Try again/.test(p2) && !/Project not found/i.test(p2), p2.replace(/\n/g, ' / ').slice(0, 220));
    await snap(page, `v110-project-load-error-1440-${scheme}`);
    await page.unroute('**/huf.ai.project_api.get_project*');
    // agent switcher
    await page.route('**/api/resource/Agent?*', fail500);
    await page.route('**/huf.ai.agent.chat.get_chat_agents*', fail500).catch(() => {});
    await gotoApp(page, '/chat/new'); await page.waitForTimeout(1500);
    await page.getByRole('button', { name: /Hub Orchestrator/ }).first().click(); await page.waitForTimeout(1200);
    const st = await page.locator('body').innerText();
    chk(`switcher error ${scheme}`, /Retry|Try again/.test(st) && !/No chat agents available/.test(st), st.replace(/\n/g, ' / ').slice(-260));
    await snap(page, `v110-switcher-error-1440-${scheme}`);
  });
}

for (const scheme of ['dark', 'light'] as const) {
  test('A24 ui/chat surface ' + scheme, async ({ page }) => {
    await start(page, scheme);
    const bgs: Record<string, string> = {};
    for (const [k, u] of [['chat', '/huf/chat/e2e-conv-populated'], ['uichat', '/huf/ui/chat/e2e-conv-populated']]) {
      await page.goto(u); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(1800);
      bgs[k] = await page.evaluate(() => { const els = [document.body, document.querySelector('main'), document.querySelector('[role=log]')?.parentElement, document.querySelector('header')].filter(Boolean) as Element[]; return els.map((e) => getComputedStyle(e).backgroundColor).join(' | '); });
      await snap(page, `uichat-${k}-1440-${scheme}`);
    }
    chk(`U-14 /ui/chat surface matches /chat ${scheme}`, bgs.chat === bgs.uichat, JSON.stringify(bgs));
  });
}
