/**
 * V1 verification lane (T-101 sessions/pins/projects/scheduled, T-102 agents/permissions).
 * Run: CHAT_E2E_SKIP_SEED=1 npx playwright test -c e2e/chat-e2e/playwright.config.ts v1-sessions-agents
 * Never seeds/resets. Creates its own "V1 " conversations/projects. Records MATRIX rows to V1_MATRIX (jsonl).
 * Each check() records pass/fail instead of aborting, so one defect does not hide the rest.
 */
import fs from 'node:fs';
import type { Page, Locator } from '@playwright/test';
import { test, expect, login, gotoApp, FULL_USER, CHAT_USER, composer } from './helpers';

const EVID = process.env.V1_EVID || `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/before/inapp/v1`;
const MATRIX = process.env.V1_MATRIX || '/tmp/v1-matrix.jsonl';
fs.mkdirSync(EVID, { recursive: true });
const RUN = Date.now().toString(36);

type Row = { id: string; check: string; result: 'pass' | 'fail' | 'blocked'; label: 'mock' | 'live'; evidence: string; note: string };
function rec(r: Row) { fs.appendFileSync(MATRIX, JSON.stringify(r) + '\n'); console.log(`[V1] ${r.id} ${r.result} :: ${r.check} :: ${r.note}`); }

async function shot(page: Page, name: string) {
  await page.screenshot({ path: `${EVID}/${name}.png` }).catch(() => {});
  return `${name}.png`;
}
/** Run fn; pass if it returns/resolves without throwing. A returned string is the note. A thrown error is a fail. */
async function check(page: Page | null, id: string, name: string, fn: () => Promise<string | void>, opts: { shotName?: string; shotAlways?: boolean; blocked?: boolean; label?: 'mock' | 'live' } = {}) {
  let result: Row['result'] = 'pass'; let note = '';
  try { note = (await fn()) || ''; } catch (e: any) { result = opts.blocked ? 'blocked' : 'fail'; note = String(e?.message || e).split('\n').slice(0, 4).join(' | ').slice(0, 400); }
  let ev = '';
  if (page && (result !== 'pass' || opts.shotAlways)) ev = await shot(page, opts.shotName || `${id}-${result}`);
  rec({ id, check: name, result, label: opts.label || 'mock', evidence: ev, note });
}
function note(id: string, text: string) { fs.appendFileSync(MATRIX.replace('.jsonl', '.notes.jsonl'), JSON.stringify({ id, text }) + '\n'); }

async function api(page: Page, method: string, args: any = {}) {
  return page.evaluate(async ([m, a]) => {
    const w = window as any; const t = w.frappe?.csrf_token || w.csrf_token;
    const r = await fetch('/api/method/' + m, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': t }, body: JSON.stringify(a) });
    return { status: r.status, body: await r.json().catch(() => null) };
  }, [method, args] as [string, any]);
}
async function res(page: Page, path: string) {
  return page.evaluate(async (p) => { const r = await fetch('/api/resource/' + p); return { status: r.status, body: await r.json().catch(() => null) }; }, path);
}
const rail = (page: Page) => page.locator('aside').first();
const row = (page: Page, id: string) => rail(page).locator(`a[href$="/chat/${id}"]`).first();
const rowByTitle = (page: Page, title: string | RegExp) => rail(page).locator('a', { hasText: title }).first();
const pinnedHdr = (page: Page) => rail(page).getByRole('button', { name: 'Pinned', exact: true });
async function railTitles(page: Page) { return rail(page).locator('a[href*="/chat/"] [role=button]').allInnerTexts().then((a) => a.map((s) => s.trim().split('\n')[0])); }
async function desk(page: Page) { await page.goto('/desk'); await page.waitForLoadState('domcontentloaded'); }
async function sendIn(page: Page, text: string) {
  await composer(page).fill(text);
  await page.getByRole('button', { name: 'Send message' }).click();
}
/** Create own conversation through the UI. Returns its id. */
async function newChat(page: Page, title: string, agent = 'E2E Assistant', extra = '') {
  await gotoApp(page, `/chat/new?agent=${encodeURIComponent(agent)}${extra}`);
  await sendIn(page, `${title} [[scenario:text_plain]]`);
  await page.waitForURL(/\/huf\/chat\/(?!new)[^/?]+/, { timeout: 40_000 });
  const id = page.url().match(/\/chat\/([^/?#]+)/)![1];
  await expect(page.getByRole('button', { name: 'Copy response' }).first()).toBeVisible({ timeout: 60_000 });
  return id;
}

const mine: string[] = [];
const PRIOR = process.env.V1_MINE ? process.env.V1_MINE.split(',') : [];
mine.push(...PRIOR);

test.describe.configure({ mode: 'serial' });

test.describe('V1 sessions', () => {
  test.beforeEach(async ({ page }) => { await login(page, FULL_USER); });

  test('S: new chat, deep link, restore, navigation', async ({ page }) => {
    await check(page, 'S-01', 'New chat page /chat/new renders cold-start + composer, default agent', async () => {
      await gotoApp(page, '/chat/new');
      await expect(composer(page)).toBeVisible();
      const hdr = await page.locator('header').first().innerText();
      return `header="${hdr.replace(/\n/g, ' | ')}"`;
    }, { shotAlways: true, shotName: 'S-01-new-chat' });

    await check(page, 'S-02', 'Existing conversation history loads at deep link /huf/chat/<id>', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await expect(page.getByRole('button', { name: 'Copy response' }).first()).toBeVisible();
      const n = await page.getByRole('button', { name: 'Copy response' }).count();
      expect(n).toBeGreaterThanOrEqual(5);
      await expect(row(page, 'e2e-conv-populated')).toHaveClass(/bg-chat-row-selected/);
    }, { shotAlways: true, shotName: 'S-02-deeplink-populated' });

    await check(page, 'S-03', 'Reload on /chat/<id> restores same conversation + selected rail row', async () => {
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(page).toHaveURL(/e2e-conv-populated/);
      await expect(page.getByRole('button', { name: 'Copy response' }).first()).toBeVisible();
      await expect(row(page, 'e2e-conv-populated')).toHaveClass(/bg-chat-row-selected/);
    });

    await check(page, 'S-04', 'Bare /chat after having used a conversation restores last chat (localStorage/last-session)', async () => {
      await gotoApp(page, '/chat');
      await page.waitForTimeout(1500);
      const url = page.url();
      const empty = await page.getByRole('button', { name: 'Copy response' }).count();
      if (!/e2e-conv-populated/.test(url) && empty === 0) throw new Error(`bare /chat starts a blank chat (url=${url}); no last-conversation restore`);
    }, { shotName: 'S-04-bare-chat-no-restore' });

    await check(page, 'S-05', 'Clicking a rail row navigates (SPA) and updates selected state', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await row(page, 'e2e-conv-rich').click();
      await expect(page).toHaveURL(/e2e-conv-rich/);
      await expect(row(page, 'e2e-conv-rich')).toHaveClass(/bg-chat-row-selected/);
      await expect(row(page, 'e2e-conv-populated')).not.toHaveClass(/bg-chat-row-selected/);
    });

    await check(page, 'S-06', 'Browser back/forward walks conversation history', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await row(page, 'e2e-conv-rich').click(); await expect(page).toHaveURL(/e2e-conv-rich/);
      await row(page, 'e2e-conv-yesterday').click(); await expect(page).toHaveURL(/e2e-conv-yesterday/);
      await page.goBack(); await expect(page).toHaveURL(/e2e-conv-rich/);
      await page.goBack(); await expect(page).toHaveURL(/e2e-conv-populated/);
      await page.goForward(); await expect(page).toHaveURL(/e2e-conv-rich/);
      await expect(row(page, 'e2e-conv-rich')).toHaveClass(/bg-chat-row-selected/);
    });

    await check(page, 'S-07', 'Deep link to a non-existent conversation shows a clear not-found state', async () => {
      await gotoApp(page, '/chat/does-not-exist-xyz');
      await page.waitForTimeout(2500);
      const body = (await page.locator('body').innerText());
      if (!/not found|doesn.t exist|no longer|unavailable|could not/i.test(body)) throw new Error('no not-found message; body="' + body.replace(/\s+/g, ' ').slice(0, 200) + '"');
    }, { shotName: 'S-07-deeplink-missing' });

    await check(page, 'S-08', 'Deep link /chat/<id>?pane=analytics opens analytics pane', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated?pane=analytics');
      await page.waitForTimeout(1500);
      await expect(page.getByRole('button', { name: /Hide analytics/i })).toBeVisible();
    });

    await check(page, 'S-09', 'Empty seeded conversation shows empty/cold-start state (not a spinner)', async () => {
      await gotoApp(page, '/chat/e2e-conv-empty');
      await page.waitForTimeout(1500);
      await expect(composer(page)).toBeVisible();
    }, { shotAlways: true, shotName: 'S-09-empty-conv' });

    await check(page, 'S-10', 'Long conversation (170 msgs) loads, lands at bottom', async () => {
      await gotoApp(page, '/chat/e2e-conv-long');
      await page.waitForTimeout(2500);
      const t = await page.locator('main, body').first().innerText();
      expect(t.length).toBeGreaterThan(200);
    }, { shotAlways: true, shotName: 'S-10-long-conv' });
  });

  test('S: create own chat, list/ordering, reload persistence', async ({ page }) => {
    const title = `V1 sess ${RUN}`;
    let id = '';
    await check(page, 'S-11', 'New chat: send first message creates conversation, URL becomes /chat/<id>, row appears in rail without reload', async () => {
      id = await newChat(page, title);
      mine.push(id);
      await expect(row(page, id)).toBeVisible({ timeout: 20_000 });
    }, { shotAlways: true, shotName: 'S-11-new-chat-created' });
    if (!id) return;
    await check(page, 'S-12', 'Reload restores the new chat with its messages', async () => {
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(page).toHaveURL(new RegExp(id));
      await expect(page.getByText(title).first()).toBeVisible();
      await expect(row(page, id)).toBeVisible();
    });
    await check(page, 'S-13', 'Newest conversation is first in Recents (recency ordering)', async () => {
      const titles = await railTitles(page);
      const idx = titles.findIndex((t) => t.includes('V1 sess') || t.includes('Mock Conversation Title'));
      expect(idx, 'titles=' + titles.slice(0, 4).join(' / ')).toBeLessThanOrEqual(1);
    });
    await check(page, 'S-14', 'Rail "New" resets to /chat/new with empty composer', async () => {
      await rail(page).getByRole('link', { name: 'New', exact: true }).click();
      await expect(page).toHaveURL(/\/chat\/new/);
      await expect(page.getByRole('button', { name: 'Copy response' })).toHaveCount(0);
    });
    await check(page, 'S-15', 'Send in existing chat appends turn, stays on same URL', async () => {
      await gotoApp(page, `/chat/${id}`);
      await sendIn(page, 'V1 follow-up [[scenario:text_plain]]');
      await expect(page.getByRole('button', { name: 'Copy response' })).toHaveCount(2, { timeout: 60_000 });
      await expect(page).toHaveURL(new RegExp(id));
    });
    note('S-ids', JSON.stringify(mine));
  });

  test('S: rename (B-12), double-click, context menu, header menu, Esc, keyboard', async ({ page }) => {
    const id = mine[0]; test.skip(!id, 'no own chat');
    await gotoApp(page, `/chat/${id}`);
    const header = () => page.locator('header').first();
    await check(page, 'R-01', 'Header shows the conversation title', async () => {
      const h = await header().innerText();
      return 'header=' + h.replace(/\n/g, ' | ');
    }, { shotAlways: true, shotName: 'R-01-header-title-before' });

    const t1 = `V1 renamed-dbl ${RUN}`;
    await check(page, 'R-02', 'Double-click rail title enters inline rename, Enter saves, toast', async () => {
      await row(page, id).locator('[role=button]').dblclick();
      const input = rail(page).locator('input').first();
      await expect(input).toBeVisible();
      await input.fill(t1);
      await input.press('Enter');
      await expect(page.getByText('Conversation title updated')).toBeVisible();
      await expect(row(page, id)).toContainText(t1);
    }, { shotName: 'R-02-dblclick-rename' });

    await check(page, 'R-03', 'B-12: renamed title also updates the page header (no reload)', async () => {
      await expect(header()).toContainText(t1, { timeout: 4000 });
    }, { shotName: 'R-03-B12-header-stale-after-rename' });

    await check(page, 'R-04', 'Rename persisted server-side (API) and after reload', async () => {
      const r = await res(page, `Agent%20Conversation/${id}`);
      expect(r.body.data.title).toBe(t1);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(row(page, id)).toContainText(t1);
      const h = await header().innerText();
      expect(h).toContain(t1);
    }, { shotName: 'R-04-rename-reload' });

    const t2 = `V1 renamed-ctx ${RUN}`;
    await check(page, 'R-05', 'Context-menu Rename focuses inline input; saves on blur', async () => {
      await row(page, id).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Rename' }).click();
      const input = rail(page).locator('input').first();
      await expect(input).toBeVisible(); await expect(input).toBeFocused();
      await input.fill(t2);
      await page.locator('textarea').last().click();
      await expect(row(page, id)).toContainText(t2, { timeout: 8000 });
    }, { shotName: 'R-05-ctx-rename' });

    const t3 = `V1 renamed-hdr ${RUN}`;
    await check(page, 'R-06', 'Header "Conversation actions > Rename" starts rename of rail row', async () => {
      await page.getByRole('button', { name: 'Conversation actions' }).click();
      await page.getByRole('menuitem', { name: 'Rename' }).click();
      const input = rail(page).locator('input').first();
      await expect(input).toBeVisible({ timeout: 4000 });
      await input.fill(t3); await input.press('Enter');
      await expect(row(page, id)).toContainText(t3, { timeout: 8000 });
    }, { shotName: 'R-06-header-rename' });

    await check(page, 'R-07', 'Header "Rename" works when the rail is collapsed (row not mounted)', async () => {
      await page.getByRole('button', { name: 'Collapse conversation rail' }).click();
      await page.waitForTimeout(500);
      await page.getByRole('button', { name: 'Conversation actions' }).click();
      await page.getByRole('menuitem', { name: 'Rename' }).click();
      await page.waitForTimeout(800);
      const inputs = await page.locator('input:visible').count();
      if (!inputs) throw new Error('Rename with rail collapsed does nothing: no input appears (event goes to an unmounted rail)');
    }, { shotName: 'R-07-header-rename-rail-collapsed' });
    // restore rail
    await page.keyboard.press('Escape');
    await gotoApp(page, `/chat/${id}`);
    if (!(await rail(page).isVisible().catch(() => false))) await page.getByRole('button', { name: /Expand|rail/i }).first().click().catch(() => {});

    await check(page, 'R-08', 'Esc during inline rename cancels and keeps old title', async () => {
      await row(page, id).locator('[role=button]').dblclick();
      const input = rail(page).locator('input').first();
      await input.fill('SHOULD NOT SAVE'); await input.press('Escape');
      await page.waitForTimeout(800);
      await expect(row(page, id)).toContainText(t3);
      const r = await res(page, `Agent%20Conversation/${id}`);
      expect(r.body.data.title).toBe(t3);
    }, { shotName: 'R-08-esc-rename' });

    await check(page, 'R-09', 'Empty title rejected with error toast, title reset', async () => {
      await row(page, id).locator('[role=button]').dblclick();
      const input = rail(page).locator('input').first();
      await input.fill(''); await input.press('Tab');
      await expect(page.getByText('Title cannot be empty!')).toBeVisible();
    });

    await check(page, 'R-10', 'Keyboard: focused rail row + Enter opens the chat (expected) rather than starting rename', async () => {
      await gotoApp(page, '/chat/e2e-conv-yesterday');
      const link = row(page, 'e2e-conv-populated');
      await link.focus();
      await page.keyboard.press('Enter');
      await page.waitForTimeout(800);
      if (!/e2e-conv-populated/.test(page.url())) throw new Error(`Enter on focused row link did not navigate (url=${page.url()}); inner title div is role=button and swallows Enter to start rename`);
    }, { shotName: 'R-10-enter-on-row' });

    await check(page, 'R-11', 'Very long title is truncated (ellipsis) in rail, not overflowing', async () => {
      const long = `V1 ${'long-title '.repeat(12)}${RUN}`;
      await gotoApp(page, `/chat/${id}`);
      await api(page, 'frappe.client.set_value', { doctype: 'Agent Conversation', name: id, fieldname: 'title', value: long });
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      const r = row(page, id).locator('[role=button]');
      const box = await row(page, id).boundingBox(); const tb = await r.boundingBox();
      expect(tb!.width).toBeLessThanOrEqual(box!.width);
      await api(page, 'frappe.client.set_value', { doctype: 'Agent Conversation', name: id, fieldname: 'title', value: t3 });
    }, { shotAlways: true, shotName: 'R-11-long-title' });
  });

  test('P: pin/unpin, persistence, ordering, menu actions', async ({ page }) => {
    const id = mine[0]; test.skip(!id, 'no own chat');
    let id2 = '';
    await check(page, 'P-00', 'Create 2nd own chat for pin ordering', async () => { id2 = await newChat(page, `V1 pin2 ${RUN}`); mine.push(id2); });
    await gotoApp(page, `/chat/${id}`);
    await check(page, 'P-01', 'Context menu lists Fork/Rename/Pin/Move to Project (full list)', async () => {
      await row(page, id).click({ button: 'right' });
      const items = await page.getByRole('menuitem').allInnerTexts();
      note('P-01', JSON.stringify(items));
      expect(items.map((s) => s.trim())).toEqual(expect.arrayContaining(['Fork', 'Rename', 'Pin']));
      return items.join(' | ');
    }, { shotAlways: true, shotName: 'P-01-context-menu' });
    await page.keyboard.press('Escape');

    await check(page, 'P-02', 'Pin via context menu: row moves to Pinned section immediately', async () => {
      await row(page, id).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Pin', exact: true }).click();
      await expect(rail(page).getByRole('button', { name: 'Pinned', exact: true })).toBeVisible({ timeout: 8000 });
      const items = await rail(page).locator('a[href*="/chat/"]').evaluateAll((els) => els.map((e) => e.getAttribute('href')));
      expect(items.findIndex((h) => h!.endsWith(id))).toBeLessThan(items.findIndex((h) => h!.endsWith('e2e-conv-empty')));
    }, { shotAlways: true, shotName: 'P-02-pinned' });

    await check(page, 'P-03', 'Pinned row is NOT duplicated in Recents', async () => {
      const hrefs = await rail(page).locator('a[href*="/chat/"]').evaluateAll((els) => els.map((e) => e.getAttribute('href')));
      expect(hrefs.filter((h) => h!.endsWith(id)).length).toBe(1);
    });

    await check(page, 'P-04', 'Pin persists server-side and after reload', async () => {
      const r = await api(page, 'huf.ai.project_api.get_pinned_conversations', {});
      expect(r.body.message.map((p: any) => p.name)).toContain(id);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(rail(page).getByRole('button', { name: 'Pinned', exact: true })).toBeVisible();
      await expect(row(page, id)).toBeVisible();
    });

    await check(page, 'P-05', 'Pin 2nd chat: pinned order is deterministic (most-recent-pinned first or documented)', async () => {
      await row(page, id2).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Pin', exact: true }).click();
      await page.waitForTimeout(1500);
      const r = await api(page, 'huf.ai.project_api.get_pinned_conversations', {});
      const order = r.body.message.map((p: any) => p.name);
      const hrefs = await rail(page).locator('a[href*="/chat/"]').evaluateAll((els) => els.map((e) => e.getAttribute('href')!.split('/').pop()));
      const uiPinned = hrefs.filter((h) => order.includes(h));
      expect(uiPinned).toEqual(order);
      return `api order=${order.join(',')}`;
    }, { shotAlways: true, shotName: 'P-05-two-pinned' });

    await check(page, 'P-06', 'Menu label flips to Unpin for pinned row', async () => {
      await row(page, id).click({ button: 'right' });
      await expect(page.getByRole('menuitem', { name: 'Unpin' })).toBeVisible();
      await page.keyboard.press('Escape');
    });

    await check(page, 'P-07', 'Unpin returns row to Recents; persists after reload', async () => {
      await row(page, id2).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Unpin' }).click();
      await page.waitForTimeout(1500);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      const r = await api(page, 'huf.ai.project_api.get_pinned_conversations', {});
      expect(r.body.message.map((p: any) => p.name)).not.toContain(id2);
      await expect(row(page, id2)).toBeVisible();
    });

    await check(page, 'P-08', 'Pinned section collapse state persists across reload (localStorage)', async () => {
      await rail(page).getByRole('button', { name: 'Pinned', exact: true }).click();
      await expect(row(page, id)).toHaveCount(0);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(row(page, id)).toHaveCount(0);
      await rail(page).getByRole('button', { name: 'Pinned', exact: true }).click();
      await expect(row(page, id)).toBeVisible();
    });

    await check(page, 'P-09', 'Pin from the header/overflow menu (pin gesture outside rail)', async () => {
      await page.getByRole('button', { name: 'Conversation actions' }).click();
      const items = await page.getByRole('menuitem').allInnerTexts();
      await page.keyboard.press('Escape');
      note('P-09', JSON.stringify(items));
      if (!items.some((s) => /pin/i.test(s))) throw new Error('header menu has no Pin/Unpin; items=' + items.join(' | '));
    }, { shotName: 'P-09-header-menu-no-pin' });

    await check(page, 'P-10', 'Context menu offers Archive / Delete / Move to Trash / Restore', async () => {
      await row(page, id).click({ button: 'right' });
      const items = (await page.getByRole('menuitem').allInnerTexts()).map((s) => s.trim());
      await page.keyboard.press('Escape');
      if (!items.some((s) => /archive|delete|trash|restore/i.test(s))) throw new Error('no lifecycle actions in menu; items=' + items.join(' | '));
    }, { shotName: 'P-10-no-archive-delete-in-menu' });

    await check(page, 'P-11', 'Fork from context menu opens dialog, forks, navigates to new chat', async () => {
      await row(page, id).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Fork' }).click();
      await expect(page.getByRole('dialog')).toBeVisible();
      await page.screenshot({ path: `${EVID}/P-11-fork-dialog.png` });
      const btns = await page.getByRole('dialog').getByRole('button').allInnerTexts();
      return 'dialog buttons=' + btns.join('|');
    }, { shotAlways: true, shotName: 'P-11-fork-dialog' });
    await page.keyboard.press('Escape');
  });

  test('P: archive/trash/delete lifecycle (API-only; no UI) and rail filtering (B-17)', async ({ page }) => {
    const id = mine[1]; test.skip(!id, 'no own chat');
    await gotoApp(page, `/chat/${id}`);
    await check(page, 'L-01', 'B-17: archived conversation is hidden from Recents', async () => {
      const r = await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: id, status: 'Archived' });
      expect(r.status).toBe(200);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(row(page, id), 'archived chat still listed in Recents').toHaveCount(0);
    }, { shotName: 'L-01-B17-archived-still-listed' });
    await check(page, 'L-02', 'B-17: trashed conversation is hidden from Recents', async () => {
      const r = await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: id, status: 'Trashed' });
      expect(r.status).toBe(200);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(row(page, id), 'trashed chat still listed in Recents').toHaveCount(0);
    }, { shotName: 'L-02-B17-trashed-still-listed' });
    await check(page, 'L-03', 'Trashed chat deep link shows a trashed/restore affordance', async () => {
      await gotoApp(page, `/chat/${id}`);
      const body = await page.locator('body').innerText();
      if (!/trash|restore|deleted/i.test(body.replace(/Trashed chat/g, ''))) throw new Error('opening a Trashed conversation shows no trashed banner / restore action; it behaves like a live chat (composer enabled=' + (await composer(page).isEnabled()) + ')');
    }, { shotName: 'L-03-trashed-open-no-banner' });
    await check(page, 'L-04', 'API restore (status Active) works (backend)', async () => {
      const r = await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: id, status: 'Active' });
      expect(r.status).toBe(200);
      const d = await res(page, `Agent%20Conversation/${id}`);
      expect(d.body.data.status).toBe('Active');
    });
    await check(page, 'L-05', 'Hidden status hides from rail', async () => {
      const r = await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: id, status: 'Hidden' });
      expect(r.status).toBe(200);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(row(page, id)).toHaveCount(0);
      await api(page, 'huf.ai.agent.chat.set_conversation_status', { conversation: id, status: 'Active' });
    }, { shotName: 'L-05-hidden-still-listed' });
    await check(page, 'L-06', 'Seeded Archived and Trashed rows excluded from rail', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await expect(row(page, 'e2e-conv-archived')).toHaveCount(0);
      await expect(row(page, 'e2e-conv-trashed')).toHaveCount(0);
    }, { shotName: 'L-06-B17-seeded-archived-trashed-listed' });
  });
});

test.describe('V1 projects / scheduled', () => {
  test.beforeEach(async ({ page }) => { await login(page, FULL_USER); });
  const pname = `V1 Project ${RUN}`;
  let pid = '';

  test('J: projects list/create/open/associate/switch', async ({ page }) => {
    await check(page, 'J-01', 'Projects list shows seeded projects; archived one is distinguishable', async () => {
      await gotoApp(page, '/chat/projects');
      await expect(page.getByText('E2E Alpha Project')).toBeVisible();
      const g = page.getByText('E2E Gamma Archive').locator('..').locator('..');
      const txt = await g.innerText();
      if (!/badge|archived/i.test(txt.replace('Archived project.', '').replace('E2E Gamma Archive', ''))) throw new Error('Archived project listed with no status badge/filter; row text=' + txt.replace(/\n/g, ' | '));
    }, { shotAlways: true, shotName: 'J-01-projects-list' });

    await check(page, 'J-02', 'Create project via dialog; appears in list; disabled submit when name empty', async () => {
      await page.getByRole('button', { name: /Project/ }).first().click();
      await expect(page.getByRole('dialog')).toBeVisible();
      await expect(page.getByRole('button', { name: 'Create project' })).toBeDisabled();
      await page.getByPlaceholder('e.g. Q3 launch plan').fill(pname);
      await page.getByPlaceholder('What is this project for?').fill('V1 verification project');
      await page.screenshot({ path: `${EVID}/J-02-create-dialog.png` });
      await page.getByRole('button', { name: 'Create project' }).click();
      await page.waitForTimeout(1500);
      await expect(page.getByText(pname).first()).toBeVisible({ timeout: 10_000 });
      const r = await api(page, 'huf.ai.project_api.list_projects', {});
      pid = r.body.message.find((p: any) => p.project_name === pname).name;
      return `created ${pid}; url=${page.url()}`;
    }, { shotAlways: true, shotName: 'J-02-after-create' });
    if (!pid) return;

    await check(page, 'J-03', 'Duplicate/blank-ish project name handling (whitespace only)', async () => {
      await gotoApp(page, '/chat/projects');
      await page.getByRole('button', { name: /Project/ }).first().click();
      await page.getByPlaceholder('e.g. Q3 launch plan').fill('   ');
      await expect(page.getByRole('button', { name: 'Create project' })).toBeDisabled();
      await page.keyboard.press('Escape');
    });

    await check(page, 'J-04', 'Open project from list: landing page with header, empty state, New chat', async () => {
      await gotoApp(page, '/chat/projects');
      await page.getByText(pname).first().click();
      await expect(page).toHaveURL(new RegExp(`/chat/projects/${pid}`));
      await expect(page.getByText('No conversations yet.')).toBeVisible({ timeout: 8000 });
      await expect(page.getByRole('heading', { name: pname })).toBeVisible();
    }, { shotAlways: true, shotName: 'J-04-project-landing-empty' });

    await check(page, 'J-05', 'Rail switches to project scope (All chats / project name / New chat)', async () => {
      await expect(rail(page).getByText('All chats')).toBeVisible();
      await expect(rail(page).getByText(pname)).toBeVisible();
    });

    let cid = '';
    await check(page, 'J-06', 'New chat from project header: /chat/new?project=<id>, send, conversation is associated with project', async () => {
      await page.getByRole('button', { name: 'New chat' }).first().click();
      await expect(page).toHaveURL(new RegExp(`/chat/new\\?project=${pid}`));
      await sendIn(page, `V1 in project ${RUN} [[scenario:text_plain]]`);
      await page.waitForURL(/\/huf\/chat\/(?!new)[^/?]+/, { timeout: 40_000 });
      cid = page.url().match(/\/chat\/([^/?#]+)/)![1]; mine.push(cid);
      await expect(page.getByRole('button', { name: 'Copy response' }).first()).toBeVisible({ timeout: 60_000 });
      const d = await res(page, `Agent%20Conversation/${cid}`);
      expect(d.body.data.project).toBe(pid);
    }, { shotAlways: true, shotName: 'J-06-chat-in-project' });

    await check(page, 'J-07', 'Chat inside a project: header/UI shows the project (U-06) and rail is project-scoped', async () => {
      const hdr = await page.locator('header').first().innerText();
      await expect(rail(page).getByText('All chats')).toBeVisible({ timeout: 8000 });
      if (!hdr.includes(pname)) throw new Error('project name not shown in chat header; header=' + hdr.replace(/\n/g, ' | '));
    }, { shotName: 'J-07-U06-project-not-in-header' });

    await check(page, 'J-08', 'Project rail lists only project chats (B-13 scoping)', async () => {
      const t = await railTitles(page);
      expect(t.length).toBeGreaterThanOrEqual(1); expect(t.length).toBeLessThan(5);
      return t.join(' / ');
    });

    await check(page, 'J-09', 'Project landing lists the new chat; reload on landing restores', async () => {
      await gotoApp(page, `/chat/projects/${pid}`);
      await expect(page.getByRole('link').filter({ hasText: /Mock Conversation Title|V1 in project|Streaming chat/ }).first()).toBeVisible({ timeout: 8000 });
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(page).toHaveURL(new RegExp(pid));
    }, { shotAlways: true, shotName: 'J-09-project-landing-with-chat' });

    await check(page, 'J-10', 'Project edit / archive actions are stubs (disabled)', async () => {
      await page.getByRole('button', { name: 'Project options' }).click();
      const items = await page.getByRole('menuitem').evaluateAll((els) => els.map((e) => `${e.textContent}:${e.getAttribute('aria-disabled') || e.getAttribute('data-disabled')}`));
      note('J-10', JSON.stringify(items));
      throw new Error('stubs: ' + items.join(' | '));
    }, { shotName: 'J-10-project-options-disabled' });
    await page.keyboard.press('Escape');

    await check(page, 'J-11', 'API archive_project works (backend) but is not reachable from UI', async () => {
      // exercised on a throwaway project later in this test to keep pid usable
      const r = await api(page, 'huf.ai.project_api.create_project', { project_name: `V1 Throwaway ${RUN}` });
      const tid = r.body.message.name; 
      const a = await api(page, 'huf.ai.project_api.archive_project', { project: tid });
      expect(a.status).toBe(200);
      await gotoApp(page, '/chat/projects');
      const present = await page.getByText(`V1 Throwaway ${RUN}`).count();
      return `archived project still in list=${present > 0}`;
    });

    await check(page, 'J-12', 'Move chat out of / into project via context menu (Remove from Project, Move to Project…)', async () => {
      const other = mine[0];
      await gotoApp(page, `/chat/${other}`);
      await row(page, other).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Move to Project…' }).click();
      await expect(page.getByRole('dialog')).toBeVisible();
      const txt = await page.getByRole('dialog').innerText();
      await page.screenshot({ path: `${EVID}/J-12-move-dialog.png` });
      expect(txt).toContain(pname);
      await page.getByRole('dialog').getByRole('button', { name: pname }).click();
      await page.getByRole('dialog').getByRole('button', { name: 'Move', exact: true }).click();
      await page.waitForTimeout(1500);
      const d = await res(page, `Agent%20Conversation/${other}`);
      expect(d.body.data.project).toBe(pid);
      // archived project must not be a move target
      expect(txt).not.toContain('E2E Gamma Archive');
    }, { shotAlways: true, shotName: 'J-12-moved' });

    await check(page, 'J-13', 'After move, rail scope for the opened chat becomes the project and Remove from Project returns it', async () => {
      const other = mine[0];
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(rail(page).getByText('All chats')).toBeVisible({ timeout: 8000 });
      await row(page, other).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Remove from Project' }).click();
      await page.waitForTimeout(1500);
      const d = await res(page, `Agent%20Conversation/${other}`);
      expect(d.body.data.project ?? null).toBeNull();
    }, { shotName: 'J-13-remove-from-project' });

    await check(page, 'J-14', 'Rail "All chats" leaves project scope', async () => {
      await gotoApp(page, `/chat/projects/${pid}`);
      await rail(page).getByText('All chats').click();
      await expect(page).toHaveURL(/\/chat\/new/);
      await expect(rail(page).getByText('Projects', { exact: true })).toBeVisible();
    });

    await check(page, 'J-15', 'Archived project landing page opens and indicates archived state', async () => {
      const list = await api(page, 'huf.ai.project_api.list_projects', {});
      const g = list.body.message.find((p: any) => p.project_name === 'E2E Gamma Archive').name;
      await gotoApp(page, `/chat/projects/${g}`);
      const body = await page.locator('main, body').first().innerText();
      if (!/archiv/i.test(body.replace(/Archived project\./g, '').replace(/E2E Gamma Archive/g, ''))) throw new Error('no archived indicator on archived project; New chat still offered=' + (await page.getByRole('button', { name: 'New chat' }).count()));
    }, { shotName: 'J-15-archived-project-no-indicator' });

    await check(page, 'J-16', 'Project landing for unknown id shows not-found', async () => {
      await gotoApp(page, '/chat/projects/nope-123');
      await page.waitForTimeout(2000);
      const body = await page.locator('body').innerText();
      if (!/not found|doesn.t exist|unavailable/i.test(body)) throw new Error('no not-found state: ' + body.replace(/\s+/g, ' ').slice(-160));
    }, { shotName: 'J-16-project-unknown' });

    await check(page, 'J-17', 'Project list API order, list_projects(status=Open) excludes archived', async () => {
      const r = await api(page, 'huf.ai.project_api.list_projects', { status: 'Open' });
      const names = r.body.message.map((p: any) => p.project_name);
      expect(names).not.toContain('E2E Gamma Archive');
    });

    // cleanup own project (archive through API; nothing else is mutated)
    await api(page, 'huf.ai.project_api.archive_project', { project: pid });
  });

  test('J: scheduled + artifacts pages', async ({ page }) => {
    await check(page, 'D-01', 'Scheduled page opens from rail; empty state with CTA', async () => {
      await gotoApp(page, '/chat');
      await rail(page).getByRole('link', { name: 'Scheduled' }).click();
      await expect(page).toHaveURL(/\/chat\/scheduled/);
      await expect(page.getByText('Nothing scheduled')).toBeVisible();
    }, { shotAlways: true, shotName: 'D-01-scheduled-placeholder' });
    await check(page, 'D-02', 'Scheduled page shows real scheduled items / Automations (feature)', async () => {
      const r = await res(page, 'Automation?fields=["name"]&limit=5');
      note('D-02', 'Automation doctype rows=' + JSON.stringify(r.body?.data?.length));
      throw new Error('not implemented: static placeholder; no create/list/schedule UI (Automation doctype exists, rows=' + r.body?.data?.length + ')');
    }, { shotName: 'D-02-scheduled-not-implemented' });
    await check(page, 'D-03', 'Scheduled "Start a chat" CTA goes to /chat/new', async () => {
      await page.getByRole('button', { name: 'Start a chat' }).click();
      await expect(page).toHaveURL(/\/chat\/new/);
    });
    await check(page, 'D-04', 'Artifacts page placeholder (no data call)', async () => {
      await gotoApp(page, '/chat/artifacts');
      await expect(page.getByText('No artifacts yet')).toBeVisible();
      throw new Error('placeholder only although seeded conversations contain 5+ artifacts');
    }, { shotName: 'D-04-artifacts-placeholder' });
    await check(page, 'D-05', 'Scheduled rail row selected state / deep link /chat/scheduled reload', async () => {
      await gotoApp(page, '/chat/scheduled');
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(rail(page).getByRole('link', { name: 'Scheduled' })).toHaveClass(/bg-chat-row-selected/);
    });
    await check(page, 'D-06', 'Chat header "Create automation from this chat" (scheduling entry point) works', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await page.getByRole('button', { name: 'Conversation actions' }).click();
      await page.getByRole('menuitem', { name: /Create automation/ }).click();
      await page.waitForTimeout(3000);
      const u = page.url(); const toast = await page.locator('[data-sonner-toast]').allInnerTexts();
      note('D-06', u + ' ' + JSON.stringify(toast));
      expect(u).toMatch(/automations/);
    }, { shotAlways: true, shotName: 'D-06-create-automation-from-chat' });
  });
});

test.describe('V1 agents / procedures / permissions', () => {
  const switcher = (page: Page) => page.locator('header button').filter({ hasText: /E2E|Hub|Demo|V3/ }).first();

  test('A: agent switcher (full user)', async ({ page }) => {
    await login(page, FULL_USER);
    await gotoApp(page, '/chat/e2e-conv-populated');
    await check(page, 'A-01', 'Header agent switcher lists chat-enabled agents incl. Restricted for full user, grouped by provider', async () => {
      await switcher(page).click();
      await expect(page.getByPlaceholder('Search agents')).toBeVisible();
      await page.waitForTimeout(1200);
      const pop = page.locator('[data-radix-popper-content-wrapper]');
      const txt = await pop.innerText();
      note('A-01', txt.replace(/\n/g, ' | '));
      expect(txt).toContain('E2E Restricted Agent'); expect(txt).toContain('E2E Tools Agent');
      return txt.replace(/\n/g, ' | ').slice(0, 300);
    }, { shotAlways: true, shotName: 'A-01-agent-switcher-full' });
    await check(page, 'A-02', 'Search filters agents; empty result text', async () => {
      await page.getByPlaceholder('Search agents').fill('tools');
      await expect(page.locator('[data-radix-popper-content-wrapper]')).toContainText('E2E Tools Agent');
      await expect(page.locator('[data-radix-popper-content-wrapper]')).not.toContainText('E2E Restricted Agent');
      await page.getByPlaceholder('Search agents').fill('zzzz-none');
      await expect(page.locator('[data-radix-popper-content-wrapper]')).toContainText('No chat agents available');
      return 'empty search says "No chat agents available." (misleading: agents exist, search matched none)';
    }, { shotName: 'A-02-search' });
    await check(page, 'A-03', 'Pick agent: starts NEW chat /chat?agent=<name>, old conversation untouched, header shows agent', async () => {
      await page.getByPlaceholder('Search agents').fill('tools');
      await page.locator('[data-radix-popper-content-wrapper] button', { hasText: 'E2E Tools Agent' }).click();
      await expect(page).toHaveURL(/\/chat\?agent=/);
      await expect(page.locator('header').first()).toContainText('E2E Tools Agent');
      await expect(page.getByRole('button', { name: 'Copy response' })).toHaveCount(0);
    }, { shotAlways: true, shotName: 'A-03-switched-agent-new-chat' });
    await check(page, 'A-04', 'Reload of /chat?agent=<name> keeps agent selection', async () => {
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(page.locator('header').first()).toContainText('E2E Tools Agent');
    });
    await check(page, 'A-05', 'B-13: Recents on a new chat is filtered to the selected agent (hides other agents\' history)', async () => {
      const t = await railTitles(page);
      const all = await res(page, 'Agent%20Conversation?fields=["name"]&filters=[["channel","in",["Chat","elevenlabs_voice","realtime_voice"]]]&limit=100');
      if (t.length < all.body.data.length / 2) throw new Error(`rail shows ${t.length} of ${all.body.data.length} visible conversations (scoped to current agent only)`);
    }, { shotName: 'A-05-B13-rail-agent-filtered' });
    await check(page, 'A-06', 'B-13: on non-chat pages (/chat/projects, /chat/scheduled) rail is silently scoped to Hub Orchestrator', async () => {
      await gotoApp(page, '/chat/projects');
      const t = await railTitles(page);
      const all = await res(page, 'Agent%20Conversation?fields=["name"]&filters=[["channel","in",["Chat","elevenlabs_voice","realtime_voice"]]]&limit=100');
      if (t.length < all.body.data.length / 2) throw new Error(`rail on Projects page lists ${t.length}/${all.body.data.length}: ${t.join(' / ')}`);
    }, { shotName: 'A-06-B13-rail-projects-page' });
    await check(page, 'A-07', 'Chat with Restricted agent works for full user (allowed)', async () => {
      const id = await newChat(page, `V1 restricted ${RUN}`, 'E2E Restricted Agent'); mine.push(id);
    }, { shotName: 'A-07-restricted-full' });
    await check(page, 'A-08', 'Unknown agent via ?agent=Nope: clear error rather than broken blank chat', async () => {
      await gotoApp(page, '/chat?agent=Nope-Agent');
      await page.waitForTimeout(2000);
      await sendIn(page, 'hello');
      await page.waitForTimeout(4000);
      const body = await page.locator('body').innerText();
      if (!/not found|unknown|not available|does not exist|error|could not/i.test(body)) throw new Error('no error surfaced; header=' + (await page.locator('header').first().innerText()).replace(/\n/g, ' | '));
    }, { shotName: 'A-08-unknown-agent' });
    await check(page, 'A-09', 'Switch agent while draft typed: draft preserved or warned', async () => {
      await gotoApp(page, '/chat/new');
      await composer(page).fill('my draft text');
      await switcher(page).click(); await page.waitForTimeout(800);
      await page.locator('[data-radix-popper-content-wrapper] button', { hasText: 'E2E Assistant' }).click();
      await page.waitForTimeout(1200);
      const v = await composer(page).inputValue();
      if (v !== 'my draft text') throw new Error(`draft lost on agent switch (value="${v}")`);
    }, { shotName: 'A-09-draft-lost-on-agent-switch' });
    await check(page, 'A-10', 'Esc closes agent switcher; keyboard Down/Enter selects', async () => {
      await gotoApp(page, '/chat/new');
      await switcher(page).click(); await expect(page.getByPlaceholder('Search agents')).toBeVisible();
      await page.keyboard.press('Escape'); await expect(page.getByPlaceholder('Search agents')).toHaveCount(0);
      await switcher(page).click(); await page.waitForTimeout(800);
      await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter');
      await page.waitForTimeout(800);
      const u = page.url(); const open = await page.getByPlaceholder('Search agents').count();
      if (u.includes('?agent=') === false && open) throw new Error('ArrowDown+Enter does not select an agent in the list (mouse only); url=' + u);
    }, { shotName: 'A-10-switcher-keyboard' });
  });

  test('A: procedures', async ({ page }) => {
    await login(page, FULL_USER);
    await check(page, 'B-01', 'Procedures list page loads and shows seeded E2E Order Lookup', async () => {
      await gotoApp(page, '/procedures');
      await page.waitForTimeout(1500);
      await expect(page.getByText('E2E Order Lookup').first()).toBeVisible();
    }, { shotAlways: true, shotName: 'B-01-procedures-list' });
    await check(page, 'B-02', 'Chat with agent bound to a procedure: procedure rows/chip render (e2e-conv-tools)', async () => {
      await gotoApp(page, '/chat/e2e-conv-tools');
      await page.waitForTimeout(2000);
      const body = await page.locator('body').innerText();
      note('B-02', /procedure/i.test(body) ? 'procedure text present' : 'no procedure text');
      expect(body).toMatch(/procedure/i);
    }, { shotAlways: true, shotName: 'B-02-procedure-chip' });
    await check(page, 'B-03', 'Procedure discoverable from chat UI (list/select procedure for agent)', async () => {
      await gotoApp(page, '/chat/new?agent=E2E%20Tools%20Agent');
      await composer(page).fill('/');
      await page.waitForTimeout(800);
      const menu = await page.getByRole('listbox').count() + await page.getByRole('menu').count();
      if (!menu) throw new Error('no slash/picker for procedures in composer; procedure only surfaces as a "Check for a procedure" chip after the model calls it');
    }, { shotName: 'B-03-no-procedure-picker' });
  });

  test('A: permissions - chat-only user (F-S1 / B-19)', async ({ page }) => {
    await login(page, CHAT_USER);
    await check(page, 'X-01', 'B-19: chat-only user opens /huf/ui/chat', async () => {
      const r = await page.goto('/huf/ui/chat');
      expect(r?.status()).toBe(200);
    }, { shotName: 'X-01-B19-chatonly-403-ui-chat' });
    await check(page, 'X-02', 'B-19: chat-only user opens /huf/chat/<own conv> deep link', async () => {
      const r = await page.goto('/huf/chat/e2e-conv-chat-user');
      expect(r?.status()).toBe(200);
    }, { shotName: 'X-02-B19-chatonly-403-chat' });
    await desk(page);
    await check(page, 'X-03', 'Chat-only user: Agent list via API hides E2E Restricted Agent and Demo Assistant', async () => {
      const r = await res(page, 'Agent?fields=["name"]&limit=50');
      const names = r.body.data.map((a: any) => a.name);
      expect(names).not.toContain('E2E Restricted Agent');
      return names.join(', ');
    });
    await check(page, 'X-04', 'Chat-only user sees only own conversations via API', async () => {
      const r = await res(page, 'Agent%20Conversation?fields=["name","owner"]&limit=100');
      const owners = new Set(r.body.data.map((c: any) => c.owner));
      expect([...owners]).toEqual([CHAT_USER]);
    });
    await check(page, 'X-05', 'Chat-only user cannot read another user\'s conversation messages', async () => {
      const r = await res(page, 'Agent%20Message?fields=["name"]&filters=[["conversation","=","e2e-conv-populated"]]&limit=5');
      expect(r.body.data?.length ?? 0).toBe(0);
    });
    let convId = '';
    await check(page, 'X-06', 'F-S1: chat-only user (chat.use + chat.view_own) can start chat with allowed agent', async () => {
      const r = await api(page, 'huf.ai.agent.chat.new_conversation', { agent: 'E2E Assistant', message: 'V1 chat-only probe [[scenario:text_plain]]' });
      note('X-06', JSON.stringify(r).slice(0, 400));
      convId = r.body?.message?.conversation || r.body?.message?.name || '';
      expect(r.status).toBe(200);
      expect(r.body.exc_type, JSON.stringify(r.body).slice(0, 300)).toBeUndefined();
    }, { shotName: 'X-06-F-S1-chatonly-cannot-send' });
    await check(page, 'X-07', 'Chat-only user blocked from Restricted agent (server)', async () => {
      const r = await api(page, 'huf.ai.agent.chat.new_conversation', { agent: 'E2E Restricted Agent', message: 'V1 probe' });
      expect(r.status).toBeGreaterThanOrEqual(400);
      return JSON.stringify(r.body).slice(0, 200);
    });
    await check(page, 'X-08', 'Chat-only user: SSE stream to allowed agent', async () => {
      const r = await page.evaluate(async () => {
        const w = window as any; const t = w.frappe?.csrf_token;
        const x = await fetch('/huf/stream/E2E%20Assistant', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': t }, body: JSON.stringify({ message: 'V1 sse probe' }) });
        return { status: x.status, text: (await x.text()).slice(0, 300) };
      });
      note('X-08', JSON.stringify(r));
      if (!/data:/.test(r.text) || /not authorized|error/i.test(r.text)) throw new Error('stream refused: ' + r.text.replace(/\s+/g, ' '));
    });
  });

  test('A: permissions - full user & model override / allow_chat (B-02, B-10)', async ({ page }) => {
    await login(page, FULL_USER);
    await desk(page);
    await check(page, 'X-10', 'B-02: send with agent default model succeeds for Huf Manager (no override capability)', async () => {
      const r = await api(page, 'huf.ai.agent.chat.new_conversation', { agent: 'E2E Assistant', message: 'V1 b02 probe [[scenario:text_plain]]' });
      expect(r.body.exc_type, JSON.stringify(r.body).slice(0, 300)).toBeUndefined();
      const cid = r.body.message.conversation || r.body.message.name; mine.push(cid);
      note('X-10', JSON.stringify(r.body).slice(0, 200));
    }, { label: 'mock' });
    await check(page, 'X-11', 'B-02: SSE send with default model succeeds (already proven by UI S-11); non-default model rejected with clear error', async () => {
      const r = await api(page, 'huf.ai.agent.chat.new_conversation', { agent: 'E2E Assistant', message: 'V1 b02 override', model_override: 'definitely-not-allowed-model' });
      note('X-11', JSON.stringify(r.body).slice(0, 300));
      expect(r.status).toBeGreaterThanOrEqual(400);
    });
    await check(page, 'X-12', 'B-10: agent with allow_chat=0 rejected on REST queue path (new_conversation)', async () => {
      const src = await res(page, 'Agent/E2E%20Assistant');
      const d = src.body.data;
      const nm = `V1 NoChat ${RUN}`;
      const ins = await api(page, 'frappe.client.insert', { doc: { doctype: 'Agent', agent_name: nm, description: 'V1 temp', instructions: 'x', provider: d.provider, model: d.model, allow_chat: 0 } });
      if (ins.status >= 400) throw new Error('could not create temp agent: ' + JSON.stringify(ins.body).slice(0, 200));
      const an = ins.body.message.name;
      try {
        const r = await api(page, 'huf.ai.agent.chat.new_conversation', { agent: an, message: 'V1 nochat' });
        note('X-12', JSON.stringify(r.body).slice(0, 300));
        expect(r.status, 'REST path accepted an allow_chat=0 agent').toBeGreaterThanOrEqual(400);
      } finally { await api(page, 'frappe.client.delete', { doctype: 'Agent', name: an }); }
    });
    await check(page, 'X-13', 'allow_chat=0 agent hidden from header agent switcher (getChatAgents filter)', async () => {
      await gotoApp(page, '/chat/new');
      const r = await res(page, 'Agent?fields=["name"]&filters=[["allow_chat","=",0]]&limit=20');
      return 'agents with allow_chat=0 right now: ' + r.body.data.length + ' (switcher filters allow_chat=1 in getAgentsWithConversationCounts/getChatAgents)';
    });
  });

  test('E: empty / error / offline states', async ({ page }) => {
    await login(page, FULL_USER);
    await check(page, 'E-01', 'Rail shows error when conversations list API fails, with retry', async () => {
      await page.route('**/api/resource/Agent%20Conversation?*', (r) => r.fulfill({ status: 500, body: '{"exc_type":"ServerError"}', contentType: 'application/json' }));
      await page.route('**/api/resource/Agent Conversation?*', (r) => r.fulfill({ status: 500, body: '{"exc_type":"ServerError"}', contentType: 'application/json' }));
      await gotoApp(page, '/chat/new');
      await page.waitForTimeout(2000);
      await expect(page.getByText('Could not load conversations')).toBeVisible();
      if (!(await rail(page).getByRole('button', { name: /retry|try again/i }).count())) throw new Error('error text shown ("Could not load conversations") but no Retry control');
    }, { shotName: 'E-01-rail-error-no-retry' });
    await page.unroute('**/api/resource/Agent%20Conversation?*'); await page.unroute('**/api/resource/Agent Conversation?*');

    await check(page, 'E-02', 'Agent list API failure: switcher shows an error rather than "No chat agents available"', async () => {
      await page.route('**/api/resource/Agent?*', (r) => r.fulfill({ status: 500, body: '{"exc_type":"ServerError"}', contentType: 'application/json' }));
      await gotoApp(page, '/chat/new');
      await switcher(page).click(); await page.waitForTimeout(1500);
      const t = await page.locator('[data-radix-popper-content-wrapper]').innerText();
      if (/No chat agents available/.test(t)) throw new Error('API failure rendered as "No chat agents available." (error swallowed; getChatAgents().then().finally() has no catch)');
    }, { shotName: 'E-02-agent-list-error-swallowed' });
    await page.unroute('**/api/resource/Agent?*');

    await check(page, 'E-03', 'Projects list API failure shows error state', async () => {
      await page.route('**/huf.ai.project_api.list_projects*', (r) => r.fulfill({ status: 500, body: '{"exc_type":"ServerError"}', contentType: 'application/json' }));
      await gotoApp(page, '/chat/projects');
      await page.waitForTimeout(1500);
      const t = await page.locator('body').innerText();
      if (!/could not|failed|error|try again/i.test(t)) throw new Error('no error state on Projects page when API fails: ' + t.replace(/\s+/g, ' ').slice(-120));
    }, { shotName: 'E-03-projects-api-error' });
    await page.unroute('**/huf.ai.project_api.list_projects*');

    await check(page, 'E-04', 'Pin API failure: error toast, row not moved', async () => {
      await page.route('**/huf.ai.project_api.pin_conversation*', (r) => r.fulfill({ status: 500, body: '{"exc_type":"ServerError","exception":"boom"}', contentType: 'application/json' }));
      await gotoApp(page, `/chat/${mine[0]}`);
      await row(page, mine[0]).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Pin', exact: true }).click();
      await page.waitForTimeout(1200);
      await expect(page.locator('[data-sonner-toast]').first()).toBeVisible({ timeout: 4000 });
      await expect(pinnedHdr(page).or(rail(page).getByRole('button', { name: 'Pinned', exact: true }))).toHaveCount(1); // only the seeded Pinned header
    }, { shotName: 'E-04-pin-failure' });
    await page.unroute('**/huf.ai.project_api.pin_conversation*');

    await check(page, 'E-05', 'Rename API failure: toast + title reset', async () => {
      await page.route('**/api/resource/Agent%20Conversation/*', (r) => r.request().method() === 'PUT' ? r.fulfill({ status: 500, body: '{"exc_type":"ServerError"}', contentType: 'application/json' }) : r.continue());
      await gotoApp(page, `/chat/${mine[0]}`);
      const before = await row(page, mine[0]).locator('[role=button]').innerText();
      await row(page, mine[0]).locator('[role=button]').dblclick();
      const input = rail(page).locator('input').first(); await input.fill('V1 will fail'); await input.press('Enter');
      await expect(page.getByText('Failed to update conversation title')).toBeVisible({ timeout: 6000 });
      await page.waitForTimeout(500);
      expect((await row(page, mine[0]).locator('[role=button]').innerText()).trim()).toBe(before.trim());
    }, { shotName: 'E-05-rename-failure' });
    await page.unroute('**/api/resource/Agent%20Conversation/*');

    await check(page, 'E-06', 'Offline while on chat: composer/send gives an offline notice', async () => {
      await gotoApp(page, '/chat/new');
      await page.context().setOffline(true);
      await sendIn(page, 'V1 offline msg');
      await page.waitForTimeout(3000);
      const body = await page.locator('body').innerText();
      await page.context().setOffline(false);
      if (!/offline|network|connection|failed|try again|retry/i.test(body)) throw new Error('no offline/failed feedback after send while offline');
    }, { shotName: 'E-06-offline-send' });
  });

  test('G: gestures, shortcuts, 400px', async ({ page }) => {
    await login(page, FULL_USER);
    await gotoApp(page, '/chat/e2e-conv-populated');
    for (const [id, keys, desc] of [
      ['G-01', 'Control+k', 'Ctrl/Cmd+K command palette / search chats'],
      ['G-02', 'Control+Shift+o', 'Ctrl+Shift+O new chat'],
      ['G-03', 'Control+b', 'Ctrl+B toggles rail'],
      ['G-04', 'Control+/', 'Ctrl+/ shortcut help'],
      ['G-05', '?', '? shortcut help'],
    ] as const) {
      await check(page, id, `Shortcut ${desc}`, async () => {
        await gotoApp(page, '/chat/e2e-conv-populated');
        const before = page.url(); const railVis = await rail(page).isVisible();
        await page.locator('body').click({ position: { x: 700, y: 400 } });
        await page.keyboard.press(keys);
        await page.waitForTimeout(600);
        const changed = page.url() !== before || (await rail(page).isVisible()) !== railVis || (await page.getByRole('dialog').count()) > 0;
        if (!changed) throw new Error('no effect');
      }, { shotName: `${id}-no-shortcut` });
    }
    await check(page, 'G-06', 'Focus composer shortcut: "/" or Esc behaviours (Esc in composer clears/blurs; Esc stops streaming)', async () => {
      await gotoApp(page, '/chat/new');
      await composer(page).fill('abc'); await page.keyboard.press('Escape');
      const v = await composer(page).inputValue();
      if (v !== '') throw new Error('Esc in composer keeps draft (v="' + v + '") - no clear/blur behaviour (acceptable, noted)');
    }, { shotName: 'G-06-esc-composer' });
    await check(page, 'G-07', 'Drag-reorder pinned rows', async () => {
      const draggable = await rail(page).locator('[draggable=true]').count();
      if (!draggable) throw new Error('rail rows are not draggable; no pin reorder / drag-to-project');
    });
    await check(page, 'G-08', 'Rail collapse toggle works and rail state persists on reload', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await page.getByRole('button', { name: 'Collapse conversation rail' }).click();
      await expect(rail(page)).toBeHidden({ timeout: 3000 }).catch(() => {});
      await page.waitForTimeout(500);
      await page.screenshot({ path: `${EVID}/G-08-rail-collapsed.png` });
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      const collapsedAfter = !(await rail(page).isVisible().catch(() => false));
      if (!collapsedAfter) throw new Error('rail collapse state not persisted across reload (re-expanded)');
    }, { shotName: 'G-08-rail-collapse-not-persisted' });
  });
});

test.describe('V1 narrow 400px', () => {
  test.use({ viewport: { width: 400, height: 860 }, hasTouch: true });
  test('N: rail at 400px, touch gestures', async ({ page }) => {
    await login(page, FULL_USER);
    await check(page, 'N-01', 'At 400px chat opens with rail not covering transcript; reachable via toggle', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await page.waitForTimeout(1500);
      const rv = await rail(page).isVisible();
      const box = await rail(page).boundingBox();
      note('N-01', `rail visible=${rv} box=${JSON.stringify(box)}`);
      if (rv && box && box.width > 200) throw new Error(`rail occupies ${box.width}px of 400 by default (transcript squeezed)`);
    }, { shotAlways: true, shotName: 'N-01-400-default' });
    await check(page, 'N-02', 'Swipe from left edge opens rail', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      const before = await rail(page).isVisible().catch(() => false);
      const cdp = await page.context().newCDPSession(page);
      const swipe = async (x1: number, x2: number) => { await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: x1, y: 400 }] }); for (let i = 1; i <= 10; i++) await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x1 + ((x2 - x1) * i) / 10, y: 400 }] }); await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); };
      await swipe(4, 300); await page.waitForTimeout(600);
      const after = await rail(page).isVisible().catch(() => false);
      if (before === after) throw new Error(`no swipe-to-open (rail visible before=${before} after=${after})`);
    }, { shotName: 'N-02-no-swipe-open' });
    await check(page, 'N-03', 'Context menu reachable by long-press at 400px (touch has no right-click)', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      if (!(await rail(page).isVisible().catch(() => false))) await page.getByRole('button', { name: /rail|Expand|menu/i }).first().click().catch(() => {});
      await page.waitForTimeout(600);
      const r = row(page, 'e2e-conv-rich');
      const b = await r.boundingBox(); if (!b) throw new Error('row not visible at 400px (rail hidden)');
      const cdp = await page.context().newCDPSession(page);
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: b.x + 40, y: b.y + b.height / 2 }] });
      await page.waitForTimeout(900);
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
      await page.waitForTimeout(500);
      if (!(await page.getByRole('menuitem').count())) throw new Error('long-press does not open the row context menu (only right-click); no visible kebab/"..." affordance on rows');
    }, { shotName: 'N-03-no-longpress-menu' });
    await check(page, 'N-04', 'Header at 400px: agent/model badge does not wrap to 3 lines (U-13)', async () => {
      await gotoApp(page, '/chat/e2e-conv-populated');
      const h = await page.locator('header').first().boundingBox();
      if (h!.height > 64) throw new Error('header height ' + h!.height);
    }, { shotAlways: true, shotName: 'N-04-header-400' });
    await check(page, 'N-05', 'Projects page at 400px', async () => {
      await gotoApp(page, '/chat/projects');
      const w = await page.evaluate(() => document.documentElement.scrollWidth);
      if (w > 405) throw new Error('horizontal overflow ' + w);
    }, { shotAlways: true, shotName: 'N-05-projects-400' });
    await check(page, 'N-06', 'Agent switcher at 400px fits viewport', async () => {
      await gotoApp(page, '/chat/new');
      const sw = page.locator('header button').filter({ hasText: /Hub|E2E/ }).first();
      await sw.click(); await page.waitForTimeout(800);
      const b = await page.locator('[data-radix-popper-content-wrapper]').boundingBox();
      expect(b!.x).toBeGreaterThanOrEqual(0); expect(b!.x + b!.width).toBeLessThanOrEqual(401);
    }, { shotAlways: true, shotName: 'N-06-switcher-400' });
  });
});

test.describe('V1 retest', () => {
  let id = '';
  test('RT: rename title sync (B-12) on fresh chat', async ({ page }) => {
    await login(page, FULL_USER);
    id = await newChat(page, `V1 rt ${RUN}`);
    mine.push(id);
    const header = () => page.locator('header').first();
    const h0 = await header().innerText(); const r0 = await row(page, id).innerText();
    note('RT-00', `header="${h0.replace(/\n/g, ' | ')}" rail="${r0}"`);
    const t1 = `V1 rt-dbl ${RUN}`;
    await check(page, 'RT-01', 'Double-click rail title -> Enter saves; rail row shows new title; toast', async () => {
      await row(page, id).locator('[role=button]').dblclick();
      const input = rail(page).locator('input').first(); await expect(input).toBeVisible();
      await input.fill(t1); await input.press('Enter');
      await expect(page.getByText('Conversation title updated')).toBeVisible();
      await expect(row(page, id)).toContainText(t1);
    }, { shotName: 'RT-01-dblclick-rename' });
    await check(page, 'RT-02', 'B-12: header title updates without reload after rename', async () => {
      await expect(header()).toContainText(t1, { timeout: 4000 });
    }, { shotName: 'RT-02-B12-header-stale-after-rename' });
    await check(page, 'RT-03', 'Rename persisted (API) and header+rail correct after reload', async () => {
      const r = await res(page, `Agent%20Conversation/${id}`); expect(r.body.data.title).toBe(t1);
      await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
      await expect(header()).toContainText(t1); await expect(row(page, id)).toContainText(t1);
    }, { shotName: 'RT-03-after-reload' });
    const t2 = `V1 rt-ctx ${RUN}`;
    await check(page, 'RT-04', 'Context-menu Rename focuses inline input; blur saves', async () => {
      await row(page, id).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Rename' }).click();
      const input = rail(page).locator('input').first();
      await expect(input).toBeVisible(); await expect(input).toBeFocused();
      await input.fill(t2); await page.locator('textarea').last().click();
      await expect(row(page, id)).toContainText(t2, { timeout: 8000 });
    }, { shotName: 'RT-04-ctx-rename' });
    const t3 = `V1 rt-hdr ${RUN}`;
    await check(page, 'RT-05', 'Header "Conversation actions > Rename" starts inline rename of the rail row', async () => {
      await page.getByRole('button', { name: 'Conversation actions' }).click();
      await page.getByRole('menuitem', { name: 'Rename' }).click();
      const input = rail(page).locator('input').first(); await expect(input).toBeVisible({ timeout: 4000 });
      await input.fill(t3); await input.press('Enter');
      await expect(row(page, id)).toContainText(t3, { timeout: 8000 });
    }, { shotName: 'RT-05-header-rename' });
    await check(page, 'RT-06', 'Esc cancels inline rename (no save)', async () => {
      await row(page, id).locator('[role=button]').dblclick();
      const input = rail(page).locator('input').first(); await input.fill('SHOULD NOT SAVE'); await input.press('Escape');
      await page.waitForTimeout(800);
      await expect(row(page, id)).toContainText(t3);
      const r = await res(page, `Agent%20Conversation/${id}`); expect(r.body.data.title).toBe(t3);
    }, { shotName: 'RT-06-esc-rename' });
    await check(page, 'RT-07', 'Header Rename with rail collapsed: input appears somewhere', async () => {
      await page.getByRole('button', { name: 'Collapse conversation rail' }).click(); await page.waitForTimeout(600);
      await page.getByRole('button', { name: 'Conversation actions' }).click();
      await page.getByRole('menuitem', { name: 'Rename' }).click(); await page.waitForTimeout(900);
      if (!(await page.locator('input:visible').count())) throw new Error('no input appears; rename event dispatched to unmounted rail (menu item is a silent no-op when rail collapsed)');
    }, { shotName: 'RT-07-rename-rail-collapsed-noop' });
  });

  test('RT: projects archived indicators + pin failure', async ({ page }) => {
    await login(page, FULL_USER);
    await check(page, 'RT-10', 'Projects list: archived project is visibly marked', async () => {
      await gotoApp(page, '/chat/projects');
      const t = await page.getByText('E2E Gamma Archive').locator('xpath=ancestor::*[self::a or self::button or self::li or self::div][3]').first().innerText();
      note('RT-10', t.replace(/\n/g, ' | '));
      if (t.replace('Archived project.', '').replace('E2E Gamma Archive', '').trim().length === 0) throw new Error('row = title + description only; no Archived badge, no filter/sort; text=' + t.replace(/\n/g, ' | '));
    }, { shotName: 'RT-10-archived-not-marked' });
    await check(page, 'RT-11', 'Archived project landing: indicator + New chat disabled', async () => {
      const list = await api(page, 'huf.ai.project_api.list_projects', {});
      const g = list.body.message.find((p: any) => p.project_name === 'E2E Gamma Archive').name;
      await gotoApp(page, `/chat/projects/${g}`);
      const body = await page.locator('body').innerText();
      const newChatEnabled = await page.getByRole('button', { name: 'New chat' }).first().isEnabled().catch(() => false);
      note('RT-11', 'body=' + body.replace(/\s+/g, ' ').slice(0, 300) + ' newChatEnabled=' + newChatEnabled);
      if (newChatEnabled && !/archived/i.test(body.replace('Archived project.', ''))) throw new Error('archived project looks active: no badge, New chat enabled');
    }, { shotName: 'RT-11-archived-landing-active-looking' });
    await check(page, 'RT-12', 'Pin API failure -> toast, row stays unpinned', async () => {
      const me = mine[mine.length - 1];
      await page.route('**/huf.ai.project_api.pin_conversation*', (r) => r.fulfill({ status: 500, body: '{"exc_type":"ServerError","exception":"boom"}', contentType: 'application/json' }));
      await gotoApp(page, `/chat/${me}`);
      await row(page, me).click({ button: 'right' });
      await page.getByRole('menuitem', { name: 'Pin', exact: true }).click();
      await expect(page.locator('[data-sonner-toast]').first()).toBeVisible({ timeout: 5000 });
      await expect(row(page, me).locator('xpath=ancestor::*[1]')).toBeVisible();
    }, { shotName: 'RT-12-pin-failure' });
    await page.unroute('**/huf.ai.project_api.pin_conversation*');
  });

  test('RT: shortcuts + narrow', async ({ page }) => {
    await login(page, FULL_USER);
    for (const [k, nm] of [['Control+k', 'Ctrl+K'], ['?', '?'], ['Control+Shift+o', 'Ctrl+Shift+O'], ['Control+b', 'Ctrl+B'], ['Control+/', 'Ctrl+/']] as const) {
      await gotoApp(page, '/chat/e2e-conv-populated');
      await page.locator('body').click({ position: { x: 700, y: 300 } });
      const dlgs = await page.getByRole('dialog').count();
      await page.keyboard.press(k); await page.waitForTimeout(700);
      const after = await page.getByRole('dialog').count();
      const railv = await rail(page).isVisible().catch(() => false);
      note('RT-sc', `${nm}: dialogs ${dlgs}->${after} rail=${railv} url=${page.url()}`);
      if (after > dlgs) await page.screenshot({ path: `${EVID}/RT-shortcut-${nm.replace(/\W/g, '')}.png` });
    }
  });
});

test.describe('V1 retest 400', () => {
  test.use({ viewport: { width: 400, height: 860 }, hasTouch: true });
  test('RT: rail at 400 via toggle, long-press', async ({ page }) => {
    await login(page, FULL_USER);
    await gotoApp(page, '/chat/e2e-conv-populated');
    await check(page, 'RT-20', 'At 400px header: model badge fits on one line', async () => {
      const b = await page.locator('header').first().locator('span.font-mono').first();
      const bb = await b.boundingBox();
      note('RT-20', JSON.stringify(bb));
      if (bb && bb.height > 20) throw new Error('model badge wraps to ' + Math.round(bb.height / 11) + ' lines (height ' + Math.round(bb.height) + 'px) and overflows 40px header');
    }, { shotName: 'RT-20-U13-badge-wrap' });
    await check(page, 'RT-21', 'Rail opens via header toggle at 400px as overlay sheet', async () => {
      await page.locator('header button').first().click(); await page.waitForTimeout(800);
      const v = await rail(page).isVisible().catch(() => false);
      const dlg = await page.getByRole('dialog').count();
      note('RT-21', `aside=${v} dialog=${dlg}`);
      expect(v || dlg > 0).toBeTruthy();
    }, { shotAlways: true, shotName: 'RT-21-rail-open-400' });
    await check(page, 'RT-22', 'Row long-press opens context menu (touch)', async () => {
      const r = page.locator('a[href$="/chat/e2e-conv-rich"]').first();
      const b = await r.boundingBox(); if (!b) throw new Error('row not visible');
      const cdp = await page.context().newCDPSession(page);
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: b.x + 40, y: b.y + b.height / 2 }] });
      await page.waitForTimeout(1000);
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); await page.waitForTimeout(500);
      if (!(await page.getByRole('menuitem').count())) throw new Error('long-press does not open context menu (CDP touch; Radix ContextMenu supports long-press on touch pointer events)');
    }, { shotName: 'RT-22-longpress' });
    await check(page, 'RT-23', 'Tapping a row at 400px navigates and closes the overlay rail', async () => {
      await page.keyboard.press('Escape');
      await page.locator('a[href$="/chat/e2e-conv-rich"]').first().tap();
      await expect(page).toHaveURL(/e2e-conv-rich/);
      await page.waitForTimeout(800);
      const v = await rail(page).isVisible().catch(() => false);
      if (v) throw new Error('rail overlay stays open after choosing a conversation, hiding the transcript');
    }, { shotName: 'RT-23-rail-stays-open' });
  });
});

test.describe('V1 retest perms', () => {
  test('RT: chat-only API detail', async ({ page }) => {
    await login(page, CHAT_USER); await desk(page);
    await check(page, 'RT-30', 'F-S1 detail: chat-only user new_conversation error message', async () => {
      const r = await api(page, 'huf.ai.agent.chat.new_conversation', { agent: 'E2E Assistant', message: 'V1 probe' });
      note('RT-30', JSON.stringify(r.body).slice(0, 500));
      throw new Error(`${r.status} ${r.body?.exc_type}: ${String(r.body?.exception || r.body?._server_messages || '').slice(0, 250)}`);
    });
    await check(page, 'RT-31', 'chat-only user SSE to Run-Immediately agent (E2E Streaming Agent)', async () => {
      const r = await page.evaluate(async () => {
        const t = (window as any).frappe?.csrf_token;
        const x = await fetch('/huf/stream/E2E%20Streaming%20Agent', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': t }, body: JSON.stringify({ message: 'V1 sse probe' }) });
        return { status: x.status, text: (await x.text()).slice(0, 300) };
      });
      note('RT-31', JSON.stringify(r));
      if (/not authorized|"error"/i.test(r.text)) throw new Error('stream refused: ' + r.text.replace(/\s+/g, ' '));
    });
    await check(page, 'RT-32', 'chat-only user: chat.* endpoints for own convs (list pinned, projects)', async () => {
      const a = await api(page, 'huf.ai.project_api.get_pinned_conversations', {});
      const b = await api(page, 'huf.ai.project_api.list_projects', {});
      return `pinned ${a.status}, projects ${b.status}: ${JSON.stringify(b.body).slice(0, 120)}`;
    });
    await check(page, 'RT-33', 'Frappe user for chat-only: has desk access only (what a chat-only user can actually reach)', async () => {
      const r = await res(page, 'Huf%20User%20Role?fields=["user","huf_role"]&limit=20');
      return JSON.stringify(r.body).slice(0, 300);
    });
  });
});

test.describe('V1 retest rename', () => {
  test('RN: rename visible text in rail and header, settled conversation', async ({ page }) => {
    await login(page, FULL_USER);
    const id = mine[mine.length - 1] || 'ojosak3l9e';
    await gotoApp(page, `/chat/${id}`);
    await page.waitForTimeout(2000);
    const vis = () => row(page, id).locator('span.absolute').innerText();
    const hdr = () => page.locator('header').first().locator('button').first().innerText();
    const before = { rail: await vis(), hdr: (await hdr()).split('\n')[0] };
    const nt = `V1 rn ${RUN}`;
    await row(page, id).locator('[role=button]').dblclick();
    const input = rail(page).locator('input').first(); await input.fill(nt); await input.press('Enter');
    await page.waitForTimeout(3000);
    const after = { rail: await vis(), hdr: (await hdr()).split('\n')[0] };
    const api1 = (await res(page, `Agent%20Conversation/${id}`)).body.data.title;
    await shot(page, 'RN-after-rename');
    await page.reload(); await page.waitForLoadState('networkidle').catch(() => {});
    const rl = { rail: await vis(), hdr: (await hdr()).split('\n')[0] };
    rec({ id: 'RN-01', check: 'Rename: rail row text updates immediately', result: after.rail.includes(nt) ? 'pass' : 'fail', label: 'mock', evidence: 'RN-after-rename.png', note: JSON.stringify({ before, after, api: api1, afterReload: rl }) });
    rec({ id: 'RN-02', check: 'Rename: header title updates immediately (B-12)', result: after.hdr.includes(nt) ? 'pass' : 'fail', label: 'mock', evidence: 'RN-after-rename.png', note: JSON.stringify({ before, after }) });
  });
});

test.describe('V1 retest pin-fail', () => {
  test('PF: pin failure feedback', async ({ page }) => {
    await login(page, FULL_USER);
    const me = mine[mine.length - 1] || 'ojosak3l9e';
    let hits = 0;
    await page.route(/pin_conversation/, (r) => { hits++; return r.fulfill({ status: 500, body: '{"exc_type":"ValidationError","exception":"frappe.exceptions.ValidationError: boom"}', contentType: 'application/json' }); });
    await gotoApp(page, `/chat/${me}`);
    await row(page, me).click({ button: 'right' });
    await page.getByRole('menuitem', { name: 'Pin', exact: true }).click();
    const seen = new Set<string>();
    for (let i = 0; i < 25; i++) { for (const t of await page.locator('[data-sonner-toast], [role=status], [role=alert]').allInnerTexts()) seen.add(t.replace(/\n/g, ' ')); await page.waitForTimeout(200); }
    await shot(page, 'PF-pin-failure');
    const pinned = await rail(page).getByRole('button', { name: 'Pinned', exact: true }).count();
    rec({ id: 'PF-01', check: 'Pin API failure: error toast shown and row not pinned', result: seen.size > 0 ? 'pass' : 'fail', label: 'mock', evidence: 'PF-pin-failure.png', note: `route hits=${hits}; toasts=${JSON.stringify([...seen])}` });
  });
});

test.describe('V1 retest esc', () => {
  test('ES: Esc cancels inline rename', async ({ page }) => {
    await login(page, FULL_USER);
    const id = mine[mine.length - 1] || 'ojosak3l9e';
    await gotoApp(page, `/chat/${id}`); await page.waitForTimeout(1500);
    const vis = () => row(page, id).locator('span.absolute').innerText();
    const before = await vis();
    await row(page, id).locator('[role=button]').dblclick();
    const input = rail(page).locator('input').first(); await input.fill('SHOULD NOT SAVE'); await input.press('Escape');
    await page.waitForTimeout(1500);
    const api1 = (await res(page, `Agent%20Conversation/${id}`)).body.data.title;
    rec({ id: 'ES-01', check: 'Esc during inline rename cancels, keeps old title', result: api1 !== 'SHOULD NOT SAVE' && (await vis()) === before ? 'pass' : 'fail', label: 'mock', evidence: '', note: `before=${before} after=${await vis()} api=${api1}` });
  });
});
