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

// T-312 follow-ups (V2/V4). Transcripts are served from route mocks; not run in the
// lane (needs the bench), verified at integration.
test.describe('L-MSG follow-ups (T-312)', () => {
  const CONV = 'e2e-conv-populated';
  const row = (name: string, content: string, extra: Record<string, unknown> = {}) => ({
    name, conversation: CONV, content, is_agent_message: 0, kind: 'Message',
    creation: '2026-01-01 10:00:01', modified: '2026-01-01 10:00:01', ...extra,
  });
  const agent = (name: string, content: string, extra: Record<string, unknown> = {}) =>
    row(name, content, { is_agent_message: 1, ...extra });

  async function mock(page: import('@playwright/test').Page, messages: Array<Record<string, unknown>>) {
    await page.route('**/api/resource/Agent%20Message*', (route) => route.fulfill({ json: { data: messages } }));
    await page.route('**/api/resource/File*', (route) => route.fulfill({ json: { data: [] } }));
  }

  test.beforeEach(async ({ page }) => {
    await login(page, FULL_USER);
  });

  test('V2-05: Regenerate does not add a second copy of the user prompt', async ({ page }) => {
    await mock(page, [row('MSG-U1', 'Say hello'), agent('MSG-A1', 'Hello there.')]);
    await page.route('**/huf/stream/**', (route) => route.abort());
    await gotoApp(page, `/chat/${CONV}`);
    await expect(page.getByText('Say hello')).toHaveCount(1);
    await page.getByRole('button', { name: 'Regenerate response' }).last().click();
    await expect(page.getByText('Say hello')).toHaveCount(1);
  });

  test('V2-06: a decided approval shows its state and no raw confirmation_result JSON, also after reload', async ({ page }) => {
    const request = JSON.stringify({
      type: 'confirmation_request', id: 'CONF-1', tool: 'send_notice', state: 'pending',
      summary: { action: 'Send notice' }, expires_at: '2020-01-01T00:00:00+00:00',
    });
    const result = JSON.stringify({ type: 'confirmation_result', id: 'CONF-1', tool: 'send_notice', state: 'denied', result: {} });
    await mock(page, [
      row('MSG-U1', 'Send the notice'),
      agent('MSG-T1', request, { kind: 'Tool Result', tool_name: 'send_notice', tool_status: 'Completed' }),
      agent('MSG-T2', result, { kind: 'Tool Result', tool_name: 'send_notice', tool_status: 'Completed' }),
    ]);
    for (const pass of [0, 1]) {
      if (pass === 1) await page.reload();
      await gotoApp(page, `/chat/${CONV}`);
      await expect(page.getByTestId('tool-confirmation-card')).toHaveAttribute('data-state', 'denied');
      await expect(page.getByText('confirmation_result')).toHaveCount(0);
      await expect(page.getByTestId('confirmation-state')).toHaveText('Denied');
    }
  });

  test('V2-08: scrolling up shows the jump-to-latest button and it returns to the bottom', async ({ page }) => {
    const rows: Array<Record<string, unknown>> = [];
    for (let i = 0; i < 30; i++) {
      rows.push(row(`MSG-U${i}`, `Question ${i}`), agent(`MSG-A${i}`, `Answer ${i}\n\n${'Lorem ipsum dolor sit amet. '.repeat(20)}`));
    }
    await mock(page, rows);
    await gotoApp(page, `/chat/${CONV}`);
    const log = page.getByRole('log', { name: 'Conversation' });
    await expect(page.getByTestId('jump-to-bottom')).toHaveCount(0);
    await log.evaluate((el) => { el.scrollTop = 0; });
    await expect(page.getByTestId('jump-to-bottom')).toBeVisible();
    await page.getByTestId('jump-to-bottom').click();
    await expect(page.getByTestId('jump-to-bottom')).toHaveCount(0);
  });

  test('V2-10b: Helpful shows a pressed state and cannot be sent twice', async ({ page }) => {
    await mock(page, [row('MSG-U1', 'Hi'), agent('MSG-A1', 'Hello.')]);
    let posts = 0;
    await page.route('**/api/resource/Agent%20Run%20Feedback*', (route) => {
      if (route.request().method() === 'POST') posts += 1;
      return route.fulfill({ json: { data: { name: 'FB-1' } } });
    });
    await gotoApp(page, `/chat/${CONV}`);
    await page.getByRole('button', { name: 'More actions' }).last().click();
    await page.getByRole('menuitem', { name: /^Helpful/ }).click();
    await expect(page.getByTestId('feedback-pressed')).toHaveAttribute('data-feedback', 'Thumbs Up');
    await page.getByRole('button', { name: 'More actions' }).last().click();
    await expect(page.getByRole('menuitem', { name: /Helpful \(sent\)/ })).toBeDisabled();
    expect(posts).toBeLessThanOrEqual(1);
  });

  test('B-06b: a stopped run shows a neutral Stopped marker, not a failure card', async ({ page }) => {
    await mock(page, [row('MSG-U1', 'Write a long essay'), agent('MSG-A1', 'Once upon a')]);
    await page.route('**/api/resource/Agent%20Run*', (route) =>
      route.fulfill({ json: { data: [{ name: 'AR-1', prompt: 'Write a long essay', creation: '2026-01-01 10:00:00' }] } }),
    );
    await gotoApp(page, `/chat/${CONV}`);
    await expect(page.getByText('Once upon a')).toBeVisible();
    await expect(page.getByTestId('stopped-notice')).toHaveText('Stopped');
    await expect(page.getByText('Agent run failed')).toHaveCount(0);
  });

  test('V4-10: history failure shows a Retry instead of raw server text', async ({ page }) => {
    let fail = true;
    await page.route('**/api/resource/Agent%20Message*', (route) =>
      fail ? route.fulfill({ status: 500, body: 'Traceback (most recent call last)' }) : route.fulfill({ json: { data: [row('MSG-U1', 'Back again')] } }),
    );
    await gotoApp(page, `/chat/${CONV}`);
    await expect(page.getByRole('alert')).toContainText("Couldn't load this conversation");
    await expect(page.getByText('Traceback')).toHaveCount(0);
    fail = false;
    await page.getByRole('button', { name: 'Try again' }).click();
    await expect(page.getByText('Back again')).toBeVisible();
  });

  test('V4-14: the transcript is a labelled log and messages are articles', async ({ page }) => {
    await mock(page, [row('MSG-U1', 'Hi'), agent('MSG-A1', 'Hello.')]);
    await gotoApp(page, `/chat/${CONV}`);
    await expect(page.getByRole('log', { name: 'Conversation' })).toBeVisible();
    await expect(page.getByRole('article')).toHaveCount(2);
  });

  test('V4-16b: invalid mermaid shows a readable error with the source', async ({ page }) => {
    await mock(page, [agent('MSG-A1', '```mermaid\ngraph TD; A--\n```')]);
    await gotoApp(page, `/chat/${CONV}`);
    await expect(page.getByTestId('mermaid-error')).toContainText("couldn't be drawn");
  });

  test('V4-17: a giant code artifact is height-capped with Show all; raw <style> and unterminated artifacts do not leak', async ({ page }) => {
    const big = Array.from({ length: 3000 }, (_, i) => `line ${i}`).join('\n');
    await mock(page, [
      agent('MSG-A1', `Here:\n<artifact type="code" language="text" title="Big">\n${big}\n</artifact>`),
      agent('MSG-A2', 'Styled <style>.leak{color:red}</style> text'),
      agent('MSG-A3', 'Partial <artifact type="code" title="x">\nSECRET BODY'),
    ]);
    await gotoApp(page, `/chat/${CONV}`);
    const region = page.getByRole('region', { name: /Big code/ });
    expect((await region.boundingBox())!.height).toBeLessThan(700);
    await page.getByRole('button', { name: 'Show all' }).click();
    expect((await region.boundingBox())!.height).toBeGreaterThan(700);
    await expect(page.getByText('.leak')).toHaveCount(0);
    await expect(page.getByText('SECRET BODY')).toHaveCount(0);
    await expect(page.getByTestId('artifact-incomplete')).toBeVisible();
  });

  test('V4-12: error card is an alert; offline wording', async ({ page, context }) => {
    await mock(page, [row('MSG-U1', 'Hi'), agent('MSG-A1', 'Hello.')]);
    await gotoApp(page, `/chat/${CONV}`);
    await context.setOffline(true);
    await page.getByRole('textbox').fill('Are you there?');
    await page.keyboard.press('Enter');
    await expect(page.getByRole('alert').filter({ hasText: /offline/i })).toBeVisible();
    await context.setOffline(false);
  });
});
