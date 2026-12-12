import { test, expect, login, gotoApp, FULL_USER } from './helpers';

// L-MSG fixes (T-303) asserted against the seeded conversations:
//   e2e-conv-tools      tools + answers, pending approval, last tool still running
//   e2e-conv-failed     last user turn belongs to a failed run
//   e2e-conv-populated  plain transcript
// helpers.ts and the seed come from the harness branch; this spec is merged on top of it.
// The 22px turn-gap assertion needs `--chat-turn-gap: 22px` (index.css, L-SHELL / merge step).

test.describe('L-MSG message fixes', () => {
  test.beforeEach(async ({ page }) => {
    await login(page, FULL_USER);
  });

  test('B-05 / U-03 / U-21: tool rows sit inside their answer and results render as JSON, not markdown', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-tools');
    const answer = page.getByText('I added the numbers with the tool. The total is 9.');
    await expect(answer).toBeVisible();

    // The tool row belongs to the answer below it: close together, unlike a 32px turn gap.
    const toolRow = page.getByText('test_deterministic_add').first();
    await expect(toolRow).toBeVisible();
    const toolBox = (await toolRow.boundingBox())!;
    const answerBox = (await answer.boundingBox())!;
    expect(answerBox.y - (toolBox.y + toolBox.height)).toBeLessThan(40);

    await page.getByText(/Ran 2 tools/).click();
    await page.getByText('test_echo').first().click();
    await expect(page.getByText('Arguments').first()).toBeVisible();
    await expect(page.getByText('Result').first()).toBeVisible();
    await expect(page.getByText('**Tool Result:**')).toHaveCount(0);
    await expect(page.getByText(/Requesting Tool:/)).toHaveCount(0);
  });

  test('U-11: a pending tool call shows the running state', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-tools');
    await expect(page.getByText('Running', { exact: true }).first()).toBeVisible();
  });

  test('U-20: tool rows and the approval card share the transcript column', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-tools');
    const card = page.getByTestId('tool-confirmation-card');
    await expect(card).toBeVisible();
    const summary = page.getByText(/Ran 2 tools/);
    const cardBox = (await card.boundingBox())!;
    const group = summary.locator('xpath=ancestor::*[contains(@class,"not-prose")][1]');
    const groupBox = (await group.boundingBox())!;
    expect(Math.abs(cardBox.x + cardBox.width - (groupBox.x + groupBox.width))).toBeLessThanOrEqual(2);
  });

  test('U-23 / B-18: a failed run shows its error with Retry after reload', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-failed');
    await expect(page.getByText('Please write the report now.')).toBeVisible();
    await expect(page.getByText(/OpenAI is rate-limiting requests/)).toBeVisible();
    await expect(page.getByRole('button', { name: /retry/i })).toBeVisible();
  });

  test('U-04a: Copy + Regenerate are visible, extras live in the overflow menu, no stats icon', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    // Latest answer: row visible at rest.
    const copy = page.getByRole('button', { name: 'Copy response' }).last();
    await expect(copy).toBeVisible();
    await expect(page.getByRole('button', { name: 'Regenerate response' }).last()).toBeVisible();
    await expect(page.getByRole('link', { name: /context & cache metrics/i })).toHaveCount(0);
    await expect(page.getByTestId('message-micro').last()).toContainText('·');

    await page.getByRole('button', { name: 'More actions' }).last().click();
    await expect(page.getByRole('menuitem', { name: /^Helpful/ })).toBeVisible();
    await expect(page.getByRole('menuitem', { name: /Not helpful/ })).toBeVisible();
    await page.keyboard.press('Escape');

    await copy.click();
    await expect(page.getByRole('button', { name: 'Copied' }).first()).toBeVisible();
  });

  test('U-04a: older answers reveal their actions on keyboard focus, not only on hover', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    const first = page.getByRole('button', { name: 'Copy response' }).first();
    const row = first.locator('xpath=ancestor::div[contains(@class,"absolute")][1]');
    await expect(row).toHaveCSS('opacity', '0');
    await first.focus();
    await expect(row).toHaveCSS('opacity', '1');
  });

  test('U-02: the action row does not change the gap between turns', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    const assistant = page.locator('.is-assistant').first();
    const nextUser = page.locator('.is-user').nth(1);
    const gap = async () => (await nextUser.boundingBox())!.y - ((await assistant.boundingBox())!.y + (await assistant.boundingBox())!.height);
    const rest = await gap();
    await assistant.hover();
    expect(await gap()).toBeCloseTo(rest, 0);
    // Needs --chat-turn-gap: 22px (see header note).
    expect(rest).toBeCloseTo(22, -1);
  });

  test('U-05: message text is 15px', async ({ page }) => {
    await gotoApp(page, '/chat/e2e-conv-populated');
    const body = page.locator('.is-assistant').first().locator('p').first();
    await expect(body).toHaveCSS('font-size', '15px');
    await expect(page.locator('.is-user').first().locator('> div').first()).toHaveCSS('font-size', '15px');
  });
});

// T-311 follow-ups. Messages and linked files are served from route mocks so the
// assertions do not depend on seed data. Not run in the lane (needs the bench);
// verified at integration.
test.describe('L-MSG follow-ups (T-311)', () => {
  const PNG =
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

  async function mockMessages(
    page: import('@playwright/test').Page,
    messages: Array<Record<string, unknown>>,
    files: Array<Record<string, unknown>> = [],
  ) {
    await page.route('**/api/resource/Agent%20Message*', (route) =>
      route.fulfill({ json: { data: messages } }),
    );
    await page.route('**/api/resource/File*', (route) => route.fulfill({ json: { data: files } }));
  }

  const assistant = (content: string) => ({
    name: 'MSG-A1', conversation: 'e2e-conv-populated', content, is_agent_message: 1, kind: 'Message',
    creation: '2026-01-01 10:00:01', modified: '2026-01-01 10:00:01',
  });

  test.beforeEach(async ({ page }) => {
    await login(page, FULL_USER);
  });

  test('V4-01: display and inline math are typeset once', async ({ page }) => {
    await mockMessages(page, [assistant('Energy $$E = mc^2$$ and inline $a^2$ and \\(x_1\\).')]);
    await gotoApp(page, '/chat/e2e-conv-populated');
    await expect(page.locator('.katex-display')).toHaveCount(1);
    await expect(page.locator('.katex')).toHaveCount(3);
    // MathML + HTML must not both be visible (the old doubled output).
    await expect(page.getByText('E=mc2E = mc^2E=mc2')).toHaveCount(0);
  });

  test('V4-02: data and /files images render, external images click to load', async ({ page }) => {
    await mockMessages(page, [
      assistant(`![d](${PNG})\n\n![f](/files/x.png)\n\n![ext](https://example.invalid/x.png)`),
    ]);
    await gotoApp(page, '/chat/e2e-conv-populated');
    await expect(page.locator(`img[src^="data:image/png"]`)).toHaveCount(1);
    await expect(page.locator('img[src="/files/x.png"]')).toHaveCount(1);
    await expect(page.locator('img[src^="https://example.invalid"]')).toHaveCount(0);
    const blocked = page.getByTestId('blocked-markdown-image');
    await expect(blocked).toBeVisible();
    await blocked.click();
    await expect(page.locator('img[src^="https://example.invalid"]')).toHaveCount(1);
  });

  test('V3-08: a sent attachment shows in the user message after reload', async ({ page }) => {
    await mockMessages(
      page,
      [{
        name: 'MSG-U1', conversation: 'e2e-conv-populated', content: 'look at this', is_agent_message: 0,
        kind: 'Message', creation: '2026-01-01 10:00:00', modified: '2026-01-01 10:00:00',
      }],
      [{ file_name: 'cat.png', file_url: '/private/files/cat.png', attached_to_name: 'MSG-U1' }],
    );
    await gotoApp(page, '/chat/e2e-conv-populated');
    await expect(page.getByText('cat.png').first()).toBeVisible();
    await expect(page.locator('img[src="/private/files/cat.png"]')).toHaveCount(1);
  });
});
