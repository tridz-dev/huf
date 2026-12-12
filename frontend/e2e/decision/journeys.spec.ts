import { test, expect } from '@playwright/test';
import { IS_S0, RUN_ID, callMethod, openPage, shot, acceptableStatus } from './helpers';

// Journey order mirrors CONTRACT section 5 (L10). Each test is independent enough to
// report separately; later steps read ids published by earlier ones through `ctx`.
const ctx: { policy?: string; deployment?: string; agent?: string; call?: string } = {};
const MOCK_BASE = process.env.HUF_E2E_MOCK_URL || ''; // in-bench mock OpenAI-Decisions server

test.describe.serial('decision journey', () => {
  test('1 setup wizard: add a generic model', async ({ page, request }, info) => {
    await openPage(page, '/decision-models/setup');
    await shot(page, info, '01-wizard-start');
    if (IS_S0) return; // stub page at S0
    test.skip(!MOCK_BASE, 'set HUF_E2E_MOCK_URL to a mock OpenAI-Decisions endpoint');
    await page.getByRole('button', { name: /custom|openai.?decisions/i }).first().click();
    await page.getByLabel(/base url|endpoint/i).fill(MOCK_BASE);
    await page.getByLabel(/api key/i).fill('e2e-mock-key');
    await page.getByLabel(/model (id|name)/i).fill(`e2e-model-${RUN_ID}`);
    await page.getByRole('button', { name: /next|continue/i }).click();
    await page.getByRole('button', { name: /test/i }).click();
    await expect(page.getByText(/success|passed|ready/i).first()).toBeVisible({ timeout: 30000 });
    await shot(page, info, '01-wizard-done');
    const body = await page.content();
    expect(body).not.toContain('e2e-mock-key'); // key never echoed back
    const list = await callMethod(request, 'huf.ai.decision.api.list_decision_models');
    ctx.deployment = JSON.stringify(list.message).includes(`e2e-model-${RUN_ID}`) ? `e2e-model-${RUN_ID}` : undefined;
    expect(ctx.deployment).toBeTruthy();
  });

  test('2 policy: create, publish, version history, replay', async ({ page, request }, info) => {
    await openPage(page, '/decision-policies');
    await shot(page, info, '02-policies-list');
    const defn = {
      policy_id: `e2e-${RUN_ID}`, fallback_action: 'fallback_default',
      state_bindings: [{ name: 'state', path: '$' }],
      questions: [{ id: 'q1', kind: 'judge', instructions: 'Is this acceptable?', positive_criteria: 'looks fine' }],
    };
    const valid = await callMethod(request, 'huf.ai.decision.api.validate_policy_definition', { definition: JSON.stringify(defn) });
    expect(acceptableStatus(valid.status)).toBeTruthy();
    if (IS_S0) {
      await openPage(page, '/decision-policies/e2e/versions');
      await openPage(page, '/decision-policies/e2e/replay');
      await shot(page, info, '02-replay-stub');
      return;
    }
    await openPage(page, '/decisions/new');
    await page.getByLabel(/name/i).first().fill(`E2E Policy ${RUN_ID}`);
    await page.getByRole('button', { name: /save/i }).first().click();
    await expect(page).toHaveURL(/decision(s|-policies)\/(?!new)/, { timeout: 20000 });
    ctx.policy = decodeURIComponent(new URL(page.url()).pathname.split('/').pop() || '');
    const pub = await callMethod(request, 'huf.ai.decision.api.publish_policy_version', { policy: ctx.policy });
    expect(pub.status).toBe(200);
    await openPage(page, `/decision-policies/${ctx.policy}/versions`);
    await expect(page.getByText(/v?1\b/).first()).toBeVisible();
    await shot(page, info, '02-versions');
    await openPage(page, `/decision-policies/${ctx.policy}/replay`);
    await shot(page, info, '02-replay');
  });

  test('3 playground run', async ({ page, request }, info) => {
    await openPage(page, '/decisions');
    await shot(page, info, '03-playground');
    if (IS_S0 || !ctx.policy) return;
    const run = await callMethod(request, 'huf.ai.decision.api.run_decision', {
      policy: ctx.policy, state: JSON.stringify({ x: 1 }), origin_type: 'Playground',
    });
    expect(run.status).toBe(200);
    expect(run.message.status).toBe('success');
    ctx.call = run.message.decision_call;
    // replay the stored call against the (re-published) current version
    const pub2 = await callMethod(request, 'huf.ai.decision.api.publish_policy_version', { policy: ctx.policy });
    expect(pub2.status).toBe(200);
    const replay = await callMethod(request, 'huf.ai.decision.api.replay_policy', {
      decision_call: ctx.call, target_policy_version: pub2.message?.version || pub2.message?.name,
    });
    expect(replay.status).toBe(200);
    await openPage(page, `/executions/decisions/${ctx.call}`);
    await shot(page, info, '03-call-detail');
  });

  test('4 agent binding (decide tool)', async ({ page }, info) => {
    await openPage(page, '/agents');
    await shot(page, info, '04-agents');
    test.skip(IS_S0 || !ctx.policy, 'needs a published policy; binding UI lands with L4');
    // Binding is exercised end to end by the backend e2e (test_decision_journey.test_agent_binding).
  });

  test('5 flow router node', async ({ page }, info) => {
    await openPage(page, '/flows');
    await shot(page, info, '05-flows');
    test.skip(IS_S0, 'router node lands with L5; backend e2e covers branching');
  });

  test('6 eval run', async ({ page }, info) => {
    await openPage(page, '/decision-evals');
    await shot(page, info, '06-evals');
    test.skip(IS_S0, 'eval runtime lands with L3');
    await expect(page.getByRole('button', { name: /run|new eval/i }).first()).toBeVisible();
  });

  test('7 REST v1 with API key', async ({ request }) => {
    const key = process.env.HUF_E2E_API_KEY;
    test.skip(!key, 'set HUF_E2E_API_KEY (scopes decisions:read, decisions:run)');
    const headers = { 'X-Huf-Api-Key': key! };
    const base = `${new URL(process.env.HUF_E2E_BASE_URL || 'http://127.0.0.1:8000/huf/').origin}/huf/api/v1`;
    const noKey = await request.get(`${base}/decisions/policies`);
    expect([401, 403]).toContain(noKey.status());
    const list = await request.get(`${base}/decisions/policies`, { headers });
    expect(acceptableStatus(list.status())).toBeTruthy();
    const run = await request.post(`${base}/decisions/run`, {
      headers: { ...headers, 'Idempotency-Key': `e2e-${RUN_ID}` },
      data: { policy: ctx.policy || 'missing', state: { x: 1 } },
    });
    expect(acceptableStatus(run.status())).toBeTruthy();
    expect(JSON.stringify(await run.json())).not.toContain(key!);
  });

  test('8 chat trace chip', async ({ page }, info) => {
    await openPage(page, '/chat');
    await shot(page, info, '08-chat');
    test.skip(IS_S0, 'trace chip lands with L7; backend e2e asserts decision_trace');
    await expect(page.getByText(/Decided\s*·/).first()).toBeVisible({ timeout: 30000 });
  });
});
