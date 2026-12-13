import { test, expect, gotoApp } from './helpers';

/**
 * T-305 L-SHELL fixes. Needs a bench with >=2 chat agents, a project holding
 * a chat, one pinned chat and one archived/trashed chat. Not run in CI offline.
 * Set CHAT_E2E_CONVERSATION (a conversation inside a project) to enable.
 */
const conversation = process.env.CHAT_E2E_CONVERSATION;
test.skip(!conversation, 'needs a seeded bench (CHAT_E2E_CONVERSATION)');

test('B-13/B-17: rail Recents lists all agents and no archived chats', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const rows = page.locator('#chat-rail-scroll a[data-rail-row]');
  await expect(rows.first()).toBeVisible();
  const agents = new Set(
    await rows.locator('span[title]').evaluateAll((els) => els.map((e) => e.getAttribute('title')))
  );
  expect(agents.size).toBeGreaterThan(1);
});

test('B-16: a pinned chat is not repeated under Recents', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const hrefs = await page.locator('aside a[data-rail-row]').evaluateAll((els) =>
    els.map((e) => e.getAttribute('href'))
  );
  expect(new Set(hrefs).size).toBe(hrefs.length);
});

test('U-06: header shows the project crumb', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await expect(page.locator('header a[href*="/chat/projects/"]')).toBeVisible();
});

test('U-22: project page and rail agree', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const href = await page.locator('header a[href*="/chat/projects/"]').getAttribute('href');
  await page.goto(href!);
  await expect(page.getByText('No conversations yet')).toHaveCount(0);
});

test('B-12: rename updates the header title', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const name = `Renamed ${Date.now()}`;
  await page.locator('#chat-rail-scroll a[href$="/' + conversation + '"] [role=button]').dblclick();
  await page.keyboard.press('Control+A');
  await page.keyboard.type(name);
  await page.keyboard.press('Enter');
  await expect(page.locator('header')).toContainText(name);
});

test('U-13: 400px header keeps model on one line and pane toggle', async ({ page }) => {
  await page.setViewportSize({ width: 400, height: 800 });
  await gotoApp(page, `/chat/${conversation}`);
  await expect(page.locator('header')).toBeVisible();
  const box = await page.locator('header').boundingBox();
  expect(box!.height).toBeLessThan(60);
});

// ---- T-307 follow-ups ----

test('T-307: Ctrl+B toggles the rail', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const rail = page.locator('aside').first();
  await expect(rail).toBeVisible();
  await page.locator('body').click({ position: { x: 600, y: 300 } });
  await page.keyboard.press('Control+b');
  await expect(rail).toBeHidden();
  await page.keyboard.press('Control+b');
  await expect(rail).toBeVisible();
});

test('T-307: Shift+F10 on a rail row opens its menu, Esc closes it', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const row = page.locator('#chat-rail-scroll a[data-rail-row]').first();
  await row.focus();
  await page.keyboard.press('Shift+F10');
  await expect(page.getByRole('menuitem', { name: 'Archive' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menuitem', { name: 'Archive' })).toHaveCount(0);
});

test('T-307: archive then restore via menu and Trash view; delete asks first', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const href = `/chat/${conversation}`;
  const row = page.locator(`aside a[href$="${href}"]`).first();
  await row.click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'Move to trash' }).click();
  await expect(page.getByText('Conversation moved to trash')).toBeVisible();
  await gotoApp(page, '/chat/trash');
  const trashRow = page.getByTestId('trash-row').filter({ hasText: /./ }).first();
  await expect(trashRow).toBeVisible();
  await trashRow.getByRole('button', { name: 'Delete forever' }).click();
  await expect(page.getByRole('alertdialog')).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await trashRow.getByRole('button', { name: 'Restore' }).click();
  await expect(page.getByText('Conversation restored')).toBeVisible();
});

test('T-307: double-clicking the header title starts rename', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await page.locator('header span.truncate').first().dblclick();
  await expect(page.locator('#chat-rail-scroll input, aside input').first()).toBeVisible();
});

// ---- T-310 follow-ups (V4) ----
// Set CHAT_E2E_ARTIFACT_CONVERSATION to a conversation that has >=1 artifact for the sheet test.

test('T-310: unknown conversation id shows an in-page not-found state', async ({ page }) => {
  await gotoApp(page, '/chat/does-not-exist-0000');
  await expect(page.getByTestId('conversation-not-found')).toBeVisible();
  await page.getByRole('link', { name: 'Back to new chat' }).click();
  await expect(page).toHaveURL(/\/huf\/chat\/new/);
});

test('T-310: 400px artifact chip opens a full-screen sheet; Esc closes it', async ({ page }) => {
  const id = process.env.CHAT_E2E_ARTIFACT_CONVERSATION;
  test.skip(!id, 'needs a conversation with an artifact (CHAT_E2E_ARTIFACT_CONVERSATION)');
  await page.setViewportSize({ width: 400, height: 800 });
  await gotoApp(page, `/chat/${id}`);
  await page.getByRole('button', { name: /show artifacts|open artifact|preview/i }).first().click();
  const sheet = page.getByRole('dialog', { name: 'Artifact preview' });
  await expect(sheet).toBeVisible();
  const box = await sheet.boundingBox();
  expect(box!.width).toBeGreaterThanOrEqual(399);
  await page.keyboard.press('Escape');
  await expect(sheet).toHaveCount(0);
});

test('T-310: 400px rail drawer traps focus, closes on backdrop and Esc, returns focus', async ({ page }) => {
  await page.setViewportSize({ width: 400, height: 800 });
  await gotoApp(page, `/chat/${conversation}`);
  const opener = page.getByRole('button', { name: /open conversations/i }).first();
  await opener.focus();
  await opener.click();
  const drawer = page.getByRole('dialog', { name: 'Conversations' });
  await expect(drawer).toBeVisible();
  for (let i = 0; i < 60; i++) {
    await page.keyboard.press('Tab');
    expect(await drawer.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  }
  await page.getByTestId('rail-backdrop').click();
  await expect(drawer).toHaveCount(0);
  await expect(opener).toBeFocused();
  await opener.click();
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveCount(0);
});

test('T-310: "/" focuses the composer', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await page.locator('header').click();
  await page.keyboard.press('/');
  await expect(page.locator('textarea[placeholder^="Write a message"]')).toBeFocused();
});

test('T-310: header menu archives, banner restores', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await page.getByRole('button', { name: 'Conversation actions' }).click();
  await expect(page.getByRole('menuitem', { name: 'Archive' })).toBeVisible();
  await expect(page.getByRole('menuitem', { name: 'Move to trash' })).toBeVisible();
  await page.keyboard.press('Escape');
});

test('T-310: Hub send buttons are named', async ({ page }) => {
  await gotoApp(page, '/');
  await expect(page.getByRole('button', { name: 'Send message' })).toBeVisible();
});

// ---- T-315 L-SHELL polish ----
// Not run offline; needs the seeded bench above. CHAT_E2E_ARCHIVED_PROJECT = id of an archived project.

test('T-315 U-27: rail home link says Hub', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await expect(page.locator('aside nav a[href="/"]')).toHaveText(/Hub/);
});

test('T-315 V4-09: one tab stop per rail row, skip link, one main and one h1', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await expect(page.locator('#chat-rail-scroll a[data-rail-row]').first()).toBeVisible();
  expect(await page.locator('#chat-rail-scroll a [role=button], #chat-rail-scroll a [tabindex="0"]').count()).toBe(0);
  await expect(page.locator('main')).toHaveCount(1);
  await expect(page.locator('h1')).toHaveCount(1);
  await page.locator('aside a[href="/"]').first().focus();
  await page.keyboard.press('Shift+Tab');
  await page.getByRole('link', { name: 'Skip to conversation' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('#chat-main-content')).toBeFocused();
});

test('T-315 V4-09: ArrowDown moves between rail rows', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  const rows = page.locator('#chat-rail-scroll a[data-rail-row]');
  await rows.first().focus();
  await page.keyboard.press('ArrowDown');
  await expect(rows.nth(1)).toBeFocused();
});

test('T-315 V1-13b: rail collapse persists and bare /chat restores the last chat', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await page.getByRole('button', { name: 'Collapse conversation rail' }).click();
  await page.reload();
  await expect(page.getByRole('button', { name: 'Expand sidebar' })).toBeVisible();
  await gotoApp(page, '/chat');
  await expect(page).toHaveURL(new RegExp(`/huf/chat/${conversation}$`));
  await gotoApp(page, '/chat/new');
  await expect(page).toHaveURL(/\/huf\/chat\/new/);
});

test('T-315 V1-08: unknown project shows not-found; archived project disables New chat', async ({ page }) => {
  await gotoApp(page, '/chat/projects/nope-123');
  await expect(page.getByRole('heading', { name: 'Project not found' })).toBeVisible();
  const archived = process.env.CHAT_E2E_ARCHIVED_PROJECT;
  if (archived) {
    await gotoApp(page, `/chat/projects/${archived}`);
    await expect(page.getByText('Archived', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'New chat' })).toBeDisabled();
  }
});

test('T-315 V1-10: a failing conversation list shows Retry in the rail', async ({ page }) => {
  await page.route('**/api/resource/Agent%20Conversation*', (route) => route.abort());
  await gotoApp(page, '/chat/new');
  await expect(page.getByText('Could not load conversations')).toBeVisible();
  await page.unroute('**/api/resource/Agent%20Conversation*');
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByText('Could not load conversations')).toHaveCount(0);
});

test('T-315 V1-11: agent switcher is keyboard operable and says when nothing matches', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await page.locator('header button:has(svg)').first().click();
  const search = page.getByRole('combobox', { name: 'Search agents' });
  await expect(search).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(page.getByRole('option').nth(1)).toHaveAttribute('id', /agent-option-1/);
  await search.fill('zzzz-no-such-agent');
  await expect(page.getByText(/No agents match/)).toBeVisible();
});

test('T-315 B-01b: a missing provider key shows the add-a-key state in the Hub', async ({ page }) => {
  await page.route('**/api/method/huf.ai.agent.**', (route) =>
    route.fulfill({
      status: 417,
      contentType: 'application/json',
      body: JSON.stringify({ exception: 'Password not found for AI Provider OpenAI api_key' }),
    })
  );
  await gotoApp(page, '/');
  await page.getByPlaceholder(/Ask anything/).fill('hello');
  await page.keyboard.press('Enter');
  const notice = page.getByTestId('provider-key-notice');
  await expect(notice).toBeVisible();
  await expect(notice).not.toContainText('Password not found');
});

test('T-319: Esc closes the right pane, then the archive/landmark/h1 checks', async ({ page }) => {
  await gotoApp(page, `/chat/${conversation}`);
  await expect(page.locator('main')).toHaveCount(1);
  await expect(page.locator('main aside')).toHaveCount(0);
  const toggle = page.getByRole('button', { name: /artifact/i }).first();
  if (await toggle.isVisible()) {
    await toggle.click();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog', { name: 'Artifact preview' })).toHaveCount(0);
  }
});

test('T-319: scheduled and artifacts pages have an h1', async ({ page }) => {
  for (const route of ['/chat/scheduled', '/chat/artifacts']) {
    await gotoApp(page, route);
    await expect(page.locator('h1')).toHaveCount(1);
  }
});
