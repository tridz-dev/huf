import { test, expect, login, gotoApp, sendMessage, FULL_USER, CHAT_USER } from './helpers';

// Smoke specs proving the harness: real login, real routes, seeded data, mock LLM.
test.describe('chat harness smoke', () => {
  test.beforeEach(async ({ page }) => {
    await login(page, FULL_USER);
  });

  test('opens seeded populated conversation at /huf/chat/:id', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    await expect(page).toHaveURL(/\/huf\/chat\/e2e-conv-populated/);
    await expect(page.getByRole('button', { name: /Planning the product launch/ }).last()).toBeVisible();
    // seeded transcript is rendered (10 messages -> copy buttons on every turn)
    await expect(page.getByRole('button', { name: 'Copy response' }).first()).toBeVisible();
    expect(await page.getByRole('button', { name: 'Copy response' }).count()).toBeGreaterThanOrEqual(5);
  });

  test('sends a message on a new chat and sees the streamed (mock) reply', async ({ page }) => {
    await gotoApp(page, '/chat/new');
    const marker = `harness-smoke-${Date.now()}`;
    await sendMessage(page, `Say hello ${marker}`);
    // default scenario echoes the user message back as the assistant reply
    await expect(page.getByText(marker).nth(1)).toBeVisible({ timeout: 60_000 });
    await expect(page).toHaveURL(/\/huf\/chat\/(?!new)[^/?]+/, { timeout: 30_000 });
  });

  test('opens the tool-call conversation (collapsed summary expands, approval card shown)', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-tools');
    const summary = page.getByText(/Ran 2 tools/);
    await expect(summary).toBeVisible();
    await summary.click();
    await expect(page.getByText('test_deterministic_add').first()).toBeVisible();
    await expect(page.getByTestId('tool-confirmation-card')).toBeVisible();
  });

  test('Hub page (/huf) renders its composer', async ({ page }) => {
    await gotoApp(page, '/');
    await expect(page.getByText('What can huf do for you today?')).toBeVisible();
  });

  test('chat-only mount /huf/ui/chat/:id renders the seeded conversation', async ({ page }) => {
    await gotoApp(page, '/ui/chat/e2e-conv-populated');
    await expect(page.getByRole('button', { name: 'Copy response' }).first()).toBeVisible();
  });
});

// KNOWN BROKEN (baseline): the server returns 403 "Not Permitted" for every /huf/* URL for the
// chat-only user (seed role Huf Chat Only), including /huf/ui/chat. test.fail() flips to a
// failure when this is fixed, so the expectation gets updated.
test('chat-only user can open /huf/ui/chat', async ({ page }) => {
  test.fail();
  await login(page, CHAT_USER);
  await gotoApp(page, '/ui/chat/e2e-conv-chat-user');
  await expect(page).toHaveURL(/\/huf\/ui\/chat/);
  await expect(page.locator('textarea').last()).toBeVisible();
});

