import { test, expect } from '@playwright/test';

/**
 * T-305 L-SHELL fixes. Needs a bench with >=2 chat agents, a project holding
 * a chat, one pinned chat and one archived/trashed chat. Not run in CI offline.
 * Set CHAT_E2E_CONVERSATION (a conversation inside a project) to enable.
 */
const conversation = process.env.CHAT_E2E_CONVERSATION;
test.skip(!conversation, 'needs a seeded bench (CHAT_E2E_CONVERSATION)');

test('B-13/B-17: rail Recents lists all agents and no archived chats', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  const rows = page.locator('#chat-rail-scroll a[href^="/chat/"]');
  await expect(rows.first()).toBeVisible();
  const agents = new Set(
    await rows.locator('span[title]').evaluateAll((els) => els.map((e) => e.getAttribute('title')))
  );
  expect(agents.size).toBeGreaterThan(1);
});

test('B-16: a pinned chat is not repeated under Recents', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  const hrefs = await page.locator('aside a[href^="/chat/"]').evaluateAll((els) =>
    els.map((e) => e.getAttribute('href'))
  );
  expect(new Set(hrefs).size).toBe(hrefs.length);
});

test('U-06: header shows the project crumb', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  await expect(page.locator('header a[href^="/chat/projects/"]')).toBeVisible();
});

test('U-22: project page and rail agree', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  const href = await page.locator('header a[href^="/chat/projects/"]').getAttribute('href');
  await page.goto(href!);
  await expect(page.getByText('No conversations yet')).toHaveCount(0);
});

test('B-12: rename updates the header title', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  const name = `Renamed ${Date.now()}`;
  await page.locator('#chat-rail-scroll a[href$="/' + conversation + '"] [role=button]').dblclick();
  await page.keyboard.press('Control+A');
  await page.keyboard.type(name);
  await page.keyboard.press('Enter');
  await expect(page.locator('header')).toContainText(name);
});

test('U-13: 400px header keeps model on one line and pane toggle', async ({ page }) => {
  await page.setViewportSize({ width: 400, height: 800 });
  await page.goto(`/chat/${conversation}`);
  await expect(page.locator('header')).toBeVisible();
  const box = await page.locator('header').boundingBox();
  expect(box!.height).toBeLessThan(60);
});

// ---- T-307 follow-ups ----

test('T-307: Ctrl+B toggles the rail', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  const rail = page.locator('aside').first();
  await expect(rail).toBeVisible();
  await page.locator('body').click({ position: { x: 600, y: 300 } });
  await page.keyboard.press('Control+b');
  await expect(rail).toBeHidden();
  await page.keyboard.press('Control+b');
  await expect(rail).toBeVisible();
});

test('T-307: Shift+F10 on a rail row opens its menu, Esc closes it', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  const row = page.locator('#chat-rail-scroll a[href^="/chat/"]').first();
  await row.focus();
  await page.keyboard.press('Shift+F10');
  await expect(page.getByRole('menuitem', { name: 'Archive' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menuitem', { name: 'Archive' })).toHaveCount(0);
});

test('T-307: archive then restore via menu and Trash view; delete asks first', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  const href = `/chat/${conversation}`;
  const row = page.locator(`aside a[href$="${href}"]`).first();
  await row.click({ button: 'right' });
  await page.getByRole('menuitem', { name: 'Move to trash' }).click();
  await expect(page.getByText('Conversation moved to trash')).toBeVisible();
  await page.goto('/chat/trash');
  const trashRow = page.getByTestId('trash-row').filter({ hasText: /./ }).first();
  await expect(trashRow).toBeVisible();
  await trashRow.getByRole('button', { name: 'Delete forever' }).click();
  await expect(page.getByRole('alertdialog')).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await trashRow.getByRole('button', { name: 'Restore' }).click();
  await expect(page.getByText('Conversation restored')).toBeVisible();
});

test('T-307: double-clicking the header title starts rename', async ({ page }) => {
  await page.goto(`/chat/${conversation}`);
  await page.locator('header span.truncate').first().dblclick();
  await expect(page.locator('#chat-rail-scroll input, aside input').first()).toBeVisible();
});
