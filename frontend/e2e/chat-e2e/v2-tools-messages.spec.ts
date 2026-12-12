import fs from 'node:fs';
import { test, expect, login, gotoApp, composer } from './helpers';
import type { Page } from '@playwright/test';

// V2 verification lane (T-103 tool calls / T-104 messages). Observation-style: each check records
// pass|fail|blocked + note to a JSONL log and takes screenshots. Own conversations start with "V2 ".
const OUT = `${process.env.CHAT_E2E_EVIDENCE_DIR || 'test-results-chat-e2e/evidence'}/before/inapp/v2`;
const LOG = process.env.V2_LOG || '/tmp/claude-1000/-home-ubuntu-Code-Huf/56c62cee-e12d-42a3-a074-90c1ef4c3d8e/scratchpad/v2-results.jsonl';
fs.mkdirSync(OUT, { recursive: true });

export function rec(check: string, result: 'pass' | 'fail' | 'blocked' | 'info', note: string, evidence = '') {
  fs.appendFileSync(LOG, JSON.stringify({ check, result, note, evidence }) + '\n');
  console.log(`[V2] ${result.toUpperCase()} ${check}: ${note}`);
}
export const snap = async (page: Page, name: string) => {
  await page.screenshot({ path: `${OUT}/${name}.png` });
  return `v2/${name}.png`;
};
export const TOOLS = 'E2E Tools Agent';
export const STREAM = 'E2E Streaming Agent';
export async function newChat(page: Page, agent: string) {
  await gotoApp(page, `/chat/new?agent=${encodeURIComponent(agent)}`);
  await expect(composer(page)).toBeVisible();
}
export async function send(page: Page, text: string) {
  const box = composer(page);
  await box.fill(text);
  await page.getByRole('button', { name: 'Send message' }).click();
}
export const body = (page: Page) => page.locator('body').innerText().catch(() => '');
export const convId = (page: Page) => page.url().match(/\/chat\/([^/?#]+)/)?.[1] ?? '';
/** Sample page text every `step` ms; returns timeline of [t, flags]. */
export async function timeline(page: Page, ms: number, probes: Record<string, RegExp | ((t: string) => boolean)>, step = 800) {
  const out: { t: number; flags: string[] }[] = [];
  const t0 = Date.now();
  let last = '';
  while (Date.now() - t0 < ms) {
    const txt = await body(page);
    const flags = Object.entries(probes).filter(([, p]) => (typeof p === 'function' ? p(txt) : p.test(txt))).map(([k]) => k);
    const key = flags.join(',');
    if (key !== last) { out.push({ t: Math.round((Date.now() - t0) / 100) / 10, flags }); last = key; }
    await page.waitForTimeout(step);
  }
  return out;
}
export async function waitFor(page: Page, re: RegExp, ms = 90_000) {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { if (re.test(await body(page))) return true; await page.waitForTimeout(700); }
  return false;
}

test.describe.configure({ mode: 'serial' });
test.beforeEach(async ({ page }) => { await login(page); });

test('A tool_single live: running state, grouping, B-05, reload', async ({ page }) => {
  test.setTimeout(240_000);
  await newChat(page, TOOLS);
  await send(page, 'V2 A tool_single [[scenario:tool_single]] add numbers');
  const tl = await timeline(page, 90_000, {
    thinking: /Thinking/i, tool: /test_deterministic_add/, ran: /Ran \d+ tool/i, answer: /The total is 9/,
  }, 600);
  console.log('A timeline', JSON.stringify(tl));
  await snap(page, 'A1-tool_single-final-live');
  const live = await body(page);
  const liveAnswer = /The total is 9/.test(live);
  const liveTool = /test_deterministic_add/.test(live);
  rec('tool_single: tool row visible live', liveTool ? 'pass' : 'fail', JSON.stringify(tl), 'v2/A1-tool_single-final-live.png');
  rec('B-05 tool_single: final answer visible live (no reload)', liveAnswer ? 'pass' : 'fail', `answer visible live=${liveAnswer}`, 'v2/A1-tool_single-final-live.png');
  const id = convId(page);
  await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2500);
  await snap(page, 'A2-tool_single-after-reload');
  const re = await body(page);
  rec('B-05 tool_single: answer visible after reload', /The total is 9/.test(re) ? 'pass' : 'fail', `conv=${id} answer=${/The total is 9/.test(re)} tool=${/test_deterministic_add/.test(re)}`, 'v2/A2-tool_single-after-reload.png');
  console.log('A reload text', re.replace(/\n+/g, ' ¶ ').slice(0, 800));
});

test('B tool_multi live: grouping + expand/collapse + running state', async ({ page }) => {
  test.setTimeout(240_000);
  await newChat(page, TOOLS);
  await send(page, 'V2 B tool_multi [[scenario:tool_multi]] run tools');
  const tl = await timeline(page, 100_000, {
    thinking: /Thinking/i, echo: /test_echo/, add: /test_deterministic_add/, ran: /Ran \d+ tool/i, running: /running|pending/i, answer: /first sum was 30/,
  }, 500);
  console.log('B timeline', JSON.stringify(tl));
  await snap(page, 'B1-tool_multi-final-live');
  const t = await body(page);
  rec('tool_multi: grouped row "Ran N tools" live', /Ran \d+ tool/i.test(t) ? 'pass' : 'fail', JSON.stringify(tl), 'v2/B1-tool_multi-final-live.png');
  rec('B-05 tool_multi: final answer visible live', /first sum was 30/.test(t) ? 'pass' : 'fail', `answer live=${/first sum was 30/.test(t)}; interim text "Let me run two tools"=${/Let me run two tools/.test(t)}`, 'v2/B1-tool_multi-final-live.png');
  const grp = page.getByText(/Ran \d+ tool/i).first();
  if (await grp.isVisible().catch(() => false)) {
    await grp.click(); await page.waitForTimeout(500);
    await snap(page, 'B2-tool_multi-group-expanded');
    const t2 = await body(page);
    rec('tool group expand shows per-call rows', /test_echo/.test(t2) && /test_deterministic_add/.test(t2) ? 'pass' : 'fail', 'after click', 'v2/B2-tool_multi-group-expanded.png');
    const first = page.getByText('test_echo').first();
    await first.click().catch(() => {}); await page.waitForTimeout(500);
    await snap(page, 'B3-tool_multi-call-expanded');
    rec('per-call expand shows input/output', /alpha/.test(await body(page)) ? 'pass' : 'fail', 'looked for input "alpha"', 'v2/B3-tool_multi-call-expanded.png');
    await grp.click(); await page.waitForTimeout(400);
    rec('tool group collapse', /test_echo/.test(await body(page)) ? 'fail' : 'pass', 'after second click', '');
  } else rec('tool group expand', 'blocked', 'group row not found', '');
  await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2500);
  await snap(page, 'B4-tool_multi-after-reload');
  const r = await body(page);
  rec('B-05 tool_multi: answer visible after reload', /first sum was 30/.test(r) ? 'pass' : 'fail', `ran=${/Ran \d+ tool/i.test(r)}`, 'v2/B4-tool_multi-after-reload.png');
});

for (const decision of ['Approve', 'Deny'] as const) {
  test(`C tool_approval ${decision}`, async ({ page }) => {
    test.setTimeout(240_000);
    await newChat(page, TOOLS);
    await send(page, `V2 C tool_approval ${decision} [[scenario:tool_approval]] notify`);
    const card = page.getByTestId('tool-confirmation-card');
    const appeared = await card.waitFor({ timeout: 90_000 }).then(() => true).catch(() => false);
    await snap(page, `C-${decision}-1-card`);
    rec(`approval card appears (${decision} run)`, appeared ? 'pass' : 'fail', appeared ? (await card.innerText()).replace(/\n+/g, ' | ').slice(0, 300) : 'no card in 90s', `v2/C-${decision}-1-card.png`);
    if (!appeared) return;
    const stopVisible = await page.getByRole('button', { name: 'Stop generating response' }).isVisible().catch(() => false);
    rec('while approval pending: composer/stop state', 'info', `stop button visible=${stopVisible}; textarea disabled=${await composer(page).isDisabled()}`, `v2/C-${decision}-1-card.png`);
    // reload while parked: card must rehydrate
    await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2500);
    const again = await page.getByTestId('tool-confirmation-card').isVisible().catch(() => false);
    await snap(page, `C-${decision}-2-reloaded`);
    rec('pending approval card survives reload', again ? 'pass' : 'fail', `visible=${again}`, `v2/C-${decision}-2-reloaded.png`);
    await page.getByRole('button', { name: decision, exact: true }).click();
    const tl = await timeline(page, 45_000, { answer: /asked for your approval/, executed: /Approved and sent|Approved but/i, denied: /Denied|denied/i, state: /Declined|Rejected/i }, 600);
    console.log(`C ${decision} timeline`, JSON.stringify(tl));
    await snap(page, `C-${decision}-3-after`);
    const t = await body(page);
    rec(`approval ${decision}: run finishes with final answer`, /asked for your approval/.test(t) ? 'pass' : 'fail', JSON.stringify(tl), `v2/C-${decision}-3-after.png`);
    rec(`approval ${decision}: card shows resolved state`, 'info', (await page.getByTestId('tool-confirmation-card').innerText().catch(() => 'card gone')).replace(/\n+/g, ' | ').slice(0, 200), `v2/C-${decision}-3-after.png`);
  });
}

test('D tool_failure + tool_unavailable', async ({ page }) => {
  test.setTimeout(240_000);
  for (const [sc, ans] of [['tool_failure', /could not complete that step/], ['tool_unavailable', /not available to me/]] as const) {
    await newChat(page, TOOLS);
    await send(page, `V2 D ${sc} [[scenario:${sc}]] go`);
    const ok = await waitFor(page, ans, 100_000);
    await page.waitForTimeout(1000);
    await snap(page, `D-${sc}-live`);
    const t = await body(page);
    rec(`${sc}: final answer visible live (B-05)`, ok ? 'pass' : 'fail', `answer=${ok}; failed-marker=${/Failed|Error|error/.test(t)}; text=${t.replace(/\n+/g, ' ¶ ').slice(0, 400)}`, `v2/D-${sc}-live.png`);
    const tools = page.getByText(/test_deterministic_fail|not_a_real_tool/).first();
    if (await tools.isVisible().catch(() => false)) { await tools.click().catch(() => {}); await page.waitForTimeout(500); await snap(page, `D-${sc}-expanded`); rec(`${sc}: tool row expands`, 'info', (await body(page)).replace(/\n+/g, ' ¶ ').slice(0, 500), `v2/D-${sc}-expanded.png`); }
    else rec(`${sc}: tool row shown`, 'fail', 'no tool row visible', `v2/D-${sc}-live.png`);
    await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2500);
    await snap(page, `D-${sc}-reload`);
    rec(`${sc}: after reload`, 'info', `answer=${ans.test(await body(page))}`, `v2/D-${sc}-reload.png`);
  }
});

const stopBtn = (page: Page) => page.getByRole('button', { name: 'Stop generating response' });
function trackReq(page: Page) {
  const reqs: string[] = [];
  page.on('request', (r) => {
    const u = r.url();
    if (/\/huf\/stream\/|new_conversation|send_message_to_conversation|cancel_agent_run|get_agent_run_status/.test(u)) reqs.push(`${r.method()} ${u.replace(/^https?:\/\/[^/]+/, '').slice(0, 90)}`);
  });
  return reqs;
}

test('E1 streaming text_plain: SSE path + render', async ({ page }) => {
  test.setTimeout(120_000);
  const reqs = trackReq(page);
  await newChat(page, STREAM);
  await send(page, 'V2 E1 stream [[scenario:text_plain]] hi');
  const tl = await timeline(page, 20_000, { thinking: /Thinking/i, stop: (t) => false }, 300);
  const stopSeen = await stopBtn(page).isVisible().catch(() => false);
  await snap(page, 'E1-stream-text_plain');
  rec('streaming agent uses SSE endpoint', reqs.some((r) => /\/huf\/stream\//.test(r)) ? 'pass' : 'fail', reqs.join(' ; '), 'v2/E1-stream-text_plain.png');
  rec('streaming: URL updates to /chat/<id> after first send', /\/chat\/(?!new)/.test(page.url()) ? 'pass' : 'fail', page.url(), '');
  console.log('E1', JSON.stringify(tl), stopSeen);
});

test('E2 B-06 stop first stream in new chat', async ({ page }) => {
  test.setTimeout(180_000);
  const reqs = trackReq(page);
  await newChat(page, STREAM);
  await send(page, 'V2 E2 stop-first [[scenario:slow_stream]] go');
  await page.waitForTimeout(4000);
  const urlBefore = page.url();
  const vis = await stopBtn(page).isVisible().catch(() => false);
  await snap(page, 'E2-1-streaming-before-stop');
  rec('slow_stream: Stop button visible while streaming', vis ? 'pass' : 'fail', `url=${urlBefore}`, 'v2/E2-1-streaming-before-stop.png');
  const partialBefore = (await body(page)).match(/Sentence \d/g)?.length ?? 0;
  await stopBtn(page).click();
  await page.waitForTimeout(6000);
  await snap(page, 'E2-2-after-stop');
  const t = await body(page);
  const url1 = page.url();
  rec('B-06 stop first stream: URL moves to /chat/<id>', /\/chat\/(?!new)/.test(url1) ? 'pass' : 'fail', `before=${urlBefore} after=${url1}`, 'v2/E2-2-after-stop.png');
  rec('stop: UI state after stop', 'info', `partial sentences before=${partialBefore} after=${(t.match(/Sentence \d/g) ?? []).length}; cancelled/failed marker=${/Cancel|stopp|Failed/i.test(t)}; composer enabled=${await composer(page).isEnabled()}; reqs=${reqs.join(' ; ')}`, 'v2/E2-2-after-stop.png');
  // continue: does a follow-up land in the same conversation?
  await page.waitForTimeout(8000);
  const grew = (await body(page)).match(/Sentence \d/g)?.length ?? 0;
  rec('stop: no further text after stop', grew <= (t.match(/Sentence \d/g) ?? []).length ? 'pass' : 'fail', `sentences 6s later=${grew}`, '');
  await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2500);
  await snap(page, 'E2-3-after-reload');
  const r = await body(page);
  rec('stop first stream: conversation persists after reload', /V2 E2 stop-first/.test(r) ? 'pass' : 'fail', `url=${page.url()} text=${r.replace(/\n+/g, ' ¶ ').slice(0, 300)}`, 'v2/E2-3-after-reload.png');
  // follow-up in same chat
  await send(page, 'V2 E2 follow-up [[scenario:text_plain]] again');
  await waitFor(page, /follow-up/, 30_000);
  await page.waitForTimeout(3000);
  await snap(page, 'E2-4-followup');
  rec('stop first stream: follow-up message works', /Mock|text_plain|plain/i.test(await body(page)) ? 'info' : 'info', (await body(page)).replace(/\n+/g, ' ¶ ').slice(0, 500), 'v2/E2-4-followup.png');
});

test('E3 slow_stream render, Esc/keyboard stop gestures, reload mid-stream', async ({ page }) => {
  test.setTimeout(180_000);
  await newChat(page, STREAM);
  await send(page, 'V2 E3 slow [[scenario:slow_stream]] go');
  await page.waitForTimeout(2500);
  const lens: number[] = [];
  for (let i = 0; i < 4; i++) { lens.push(((await body(page)).match(/Sentence \d/g) ?? []).length); await page.waitForTimeout(1500); }
  rec('streaming renders incrementally', lens[3] > lens[0] ? 'pass' : 'fail', `sentence counts ${lens.join(',')}`, '');
  await page.keyboard.press('Escape'); await page.waitForTimeout(1500);
  const stillStopBtn = await stopBtn(page).isVisible().catch(() => false);
  rec('keyboard Esc stops generation', stillStopBtn ? 'fail' : 'pass', `stop button still visible after Esc=${stillStopBtn} (gap: no Esc handler in ChatInput.handleKeyDown)`, '');
  // focus composer and Esc
  await composer(page).focus().catch(() => {}); await page.keyboard.press('Escape'); await page.waitForTimeout(1000);
  rec('composer Esc stops generation', (await stopBtn(page).isVisible().catch(() => false)) ? 'fail' : 'pass', 'Esc with composer focused', '');
  const dis = await composer(page).isDisabled();
  rec('composer textarea disabled during stream (cannot queue next message)', 'info', `disabled=${dis}`, '');
  // reload mid-stream
  await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(3000);
  await snap(page, 'E3-reload-mid-stream');
  const r = await body(page);
  rec('reload mid-stream: user message + run state recovered', /V2 E3 slow/.test(r) ? 'info' : 'fail', `sentences=${(r.match(/Sentence \d/g) ?? []).length}; thinking=${/Thinking/i.test(r)}; text=${r.replace(/\n+/g, ' ¶ ').slice(0, 300)}`, 'v2/E3-reload-mid-stream.png');
  const tl = await timeline(page, 30_000, { thinking: /Thinking/i, s6: /Sentence 6/, failed: /Failed|failed/ }, 1000);
  await snap(page, 'E3-reload-after-30s');
  rec('reload mid-stream: final state after 30s', 'info', JSON.stringify(tl) + ' sentences=' + ((await body(page)).match(/Sentence \d/g) ?? []).length, 'v2/E3-reload-after-30s.png');
});

test('F stream_interrupt', async ({ page }) => {
  test.setTimeout(120_000);
  await newChat(page, STREAM);
  await send(page, 'V2 F interrupt [[scenario:stream_interrupt]] go');
  const tl = await timeline(page, 40_000, { partial: /This reply starts normally/, failed: /failed|Failed|error|Error/, retry: /Retry/ }, 700);
  await snap(page, 'F-stream_interrupt');
  const t = await body(page);
  rec('stream_interrupt: error state shown with Retry', /Retry/.test(t) ? 'pass' : 'fail', JSON.stringify(tl) + ' text=' + t.replace(/\n+/g, ' ¶ ').slice(0, 300), 'v2/F-stream_interrupt.png');
  rec('stream_interrupt: composer usable after', (await composer(page).isEnabled()) ? 'pass' : 'fail', '', '');
});

import { execSync } from 'node:child_process';
const BENCH_DIR = `${process.env.HOME}/frappe/benches/chate2e-main`;
const sh = (c: string) => { try { return execSync(c, { cwd: BENCH_DIR, encoding: 'utf8', timeout: 60_000 }); } catch (e) { return `ERR ${String(e).slice(0, 300)}`; } };
const sql = (q: string) => sh(`bench --site harness.localhost mariadb -e "${q}" 2>&1 | tail -20`);

test('G1 error_401 then follow-up: B-07 streaming disabled after one error', async ({ page }) => {
  test.setTimeout(150_000);
  const reqs = trackReq(page);
  await newChat(page, STREAM);
  await send(page, 'V2 G1 err401 [[scenario:error_401]] go');
  const tl = await timeline(page, 25_000, { failed: /failed|Failed|error/i, retry: /Retry/ }, 700);
  await snap(page, 'G1-1-error_401');
  const t1 = await body(page);
  rec('error_401: error card with provider message', 'info', JSON.stringify(tl) + ' | ' + (t1.match(/Agent run failed[\s\S]{0,200}/)?.[0] ?? '').replace(/\n+/g, ' ¶ '), 'v2/G1-1-error_401.png');
  rec('error_401: URL after failed first send', 'info', page.url(), '');
  const before = reqs.length;
  await send(page, 'V2 G1 follow-up [[scenario:text_plain]] second');
  await page.waitForTimeout(8000);
  await snap(page, 'G1-2-followup');
  const after = reqs.slice(before);
  const usedStream = after.some((r) => /\/huf\/stream\//.test(r));
  rec('B-07 streaming still used after one provider error (run_immediately agent)', usedStream ? 'pass' : 'fail', `requests after error: ${after.join(' ; ')}`, 'v2/G1-2-followup.png');
  // hard reload resets module flag
  console.log('G1 reqs', reqs.join(' ; '));
});

test('G2 error_500 (retry/backoff) timing + error card', async ({ page }) => {
  test.setTimeout(240_000);
  await newChat(page, STREAM);
  await send(page, 'V2 G2 err500 [[scenario:error_500]] go');
  const t0 = Date.now();
  const tl = await timeline(page, 150_000, { thinking: /Thinking/i, failed: /Agent run failed/ }, 1000);
  await snap(page, 'G2-error_500');
  rec('error_500: shows loading then failed card', 'info', `${JSON.stringify(tl)} total ${(Date.now() - t0) / 1000}s; text=${(await body(page)).match(/Agent run failed[\s\S]{0,200}/)?.[0]?.replace(/\n+/g, ' ¶ ')}`, 'v2/G2-error_500.png');
});

test('G3 error_429 on queued agent (REST) retry card', async ({ page }) => {
  test.setTimeout(240_000);
  await newChat(page, TOOLS);
  await send(page, 'V2 G3 err429 [[scenario:error_429]] go');
  const t0 = Date.now();
  const tl = await timeline(page, 150_000, { thinking: /Thinking/i, failed: /Agent run failed/, rate: /rate|429|Too many/i }, 1000);
  await snap(page, 'G3-error_429');
  const t = await body(page);
  rec('error_429 (queued path): failed card w/ message', 'info', `${JSON.stringify(tl)} total ${(Date.now() - t0) / 1000}s; ${(t.match(/Agent run failed[\s\S]{0,250}/)?.[0] ?? 'no card').replace(/\n+/g, ' ¶ ')}`, 'v2/G3-error_429.png');
  await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2500);
  await snap(page, 'G3-error_429-reload');
  rec('error_429: failed state after reload (B-18)', /Agent run failed|failed/i.test(await body(page)) ? 'pass' : 'fail', 'failed card visible after reload=' + /Agent run failed/.test(await body(page)), 'v2/G3-error_429-reload.png');
});

test('H long_reply scroll, jump-to-bottom', async ({ page }) => {
  test.setTimeout(150_000);
  await newChat(page, STREAM);
  await send(page, 'V2 H long [[scenario:long_reply]] go');
  await page.waitForTimeout(1500);
  const sc = async () => page.evaluate(() => {
    const els = [...document.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 50 && ['auto', 'scroll'].includes(getComputedStyle(e).overflowY));
    const e = els.sort((a, b) => b.scrollHeight - a.scrollHeight)[0]; if (!e) return null;
    return { top: Math.round(e.scrollTop), h: e.scrollHeight, c: e.clientHeight, gap: Math.round(e.scrollHeight - e.scrollTop - e.clientHeight) };
  });
  const samples: any[] = [];
  for (let i = 0; i < 6; i++) { samples.push(await sc()); await page.waitForTimeout(1000); }
  await snap(page, 'H1-long-streaming');
  rec('long_reply: auto-scroll follows stream', samples.slice(1).every((s) => s && s.gap < 120) ? 'pass' : 'fail', JSON.stringify(samples), 'v2/H1-long-streaming.png');
  await page.waitForTimeout(8000);
  const done = await sc();
  // scroll up, then check for jump-to-bottom control
  await page.evaluate(() => { const els = [...document.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 50 && ['auto', 'scroll'].includes(getComputedStyle(e).overflowY)); els.sort((a, b) => b.scrollHeight - a.scrollHeight)[0].scrollTop = 0; });
  await page.waitForTimeout(800);
  await snap(page, 'H2-scrolled-up');
  const jump = await page.getByRole('button', { name: /bottom|latest|scroll down|jump/i }).count();
  rec('long_reply: jump-to-bottom control when scrolled up', jump > 0 ? 'pass' : 'fail', `matching buttons=${jump}; final gap=${JSON.stringify(done)}`, 'v2/H2-scrolled-up.png');
  // stream a second reply while scrolled up: does it yank the user to the bottom?
  await send(page, 'V2 H long2 [[scenario:long_reply]] again');
  await page.waitForTimeout(3000);
  const s2 = await sc();
  rec('long_reply: scroll position respected while scrolled up and new reply streams', 'info', JSON.stringify(s2), '');
});

test('I reasoning display', async ({ page }) => {
  test.setTimeout(120_000);
  await newChat(page, STREAM);
  await send(page, 'V2 I reasoning [[scenario:reasoning]] go');
  const tl = await timeline(page, 15_000, { think: /Thinking|Thought for/, ans: /answer is 42/, reasoningText: /check the facts step by step/ }, 300);
  await snap(page, 'I1-reasoning');
  const trig = page.getByText(/Thought for a few seconds/).first();
  const vis = await trig.isVisible().catch(() => false);
  if (vis) { await trig.click(); await page.waitForTimeout(500); }
  await snap(page, 'I2-reasoning-expanded');
  rec('reasoning: collapsible block + answer', vis && /answer is 42/.test(await body(page)) ? 'pass' : 'fail', JSON.stringify(tl) + ' expanded text=' + /step by step/.test(await body(page)), 'v2/I2-reasoning-expanded.png');
});

test('E4 Esc / keyboard stop (stream still running)', async ({ page }) => {
  test.setTimeout(120_000);
  await newChat(page, STREAM);
  await send(page, 'V2 E4 esc [[scenario:slow_stream]] go');
  await page.waitForTimeout(1500);
  const running = await stopBtn(page).isVisible().catch(() => false);
  await composer(page).focus().catch(() => {});
  await page.keyboard.press('Escape'); await page.waitForTimeout(800);
  const afterEsc = await stopBtn(page).isVisible().catch(() => false);
  rec('Esc stops generation', running && !afterEsc ? 'pass' : 'fail', `running before=${running}; stop button still visible after Esc=${afterEsc} (no Esc handler in ChatInput.handleKeyDown, ChatInput.tsx:971)`, '');
  await page.waitForTimeout(9000);
  // ArrowUp to edit last message
  await composer(page).focus(); await page.keyboard.press('ArrowUp'); await page.waitForTimeout(300);
  rec('ArrowUp in empty composer recalls last message (edit)', (await composer(page).inputValue()) ? 'pass' : 'fail', `value="${await composer(page).inputValue()}"`, '');
  await snap(page, 'E4-after');
});

test('J1 copy + feedback + bubble actions + keyboard reach', async ({ page, context }) => {
  test.setTimeout(150_000);
  await context.grantPermissions(['clipboard-read', 'clipboard-write']).catch(() => {});
  await newChat(page, STREAM);
  await send(page, 'V2 J1 actions [[scenario:rich_markdown]] go');
  await waitFor(page, /Heading|Table|table/i, 30_000);
  await page.waitForTimeout(2500);
  // resting state: action row hidden?
  const copyBtns = page.getByRole('button', { name: 'Copy response' });
  const n = await copyBtns.count();
  const opacityRest = await copyBtns.last().evaluate((b) => { let e: HTMLElement | null = b as HTMLElement; while (e && !/opacity-0/.test(e.className)) e = e.parentElement; return e ? getComputedStyle(e).opacity : 'no-opacity-ancestor'; });
  await page.mouse.move(5, 5);
  await snap(page, 'J1-1-rest');
  rec('bubble actions hidden at rest (assistant)', opacityRest === '0' ? 'info' : 'info', `copy buttons=${n}; resting opacity of action row=${opacityRest}`, 'v2/J1-1-rest.png');
  const asst = page.getByText(/Heading|rich/i).first();
  await asst.hover(); await page.waitForTimeout(500);
  await snap(page, 'J1-2-hover');
  const names = await page.locator('button[aria-label], a[aria-label]').evaluateAll((bs) => bs.map((b) => b.getAttribute('aria-label')).filter((x) => /Copy|helpful|Regenerate|context/.test(x || '')));
  rec('assistant action row contents', 'info', names.join(' | '), 'v2/J1-2-hover.png');
  rec('actions: no Edit / Share / Pin / Quote / Branch actions', 'fail', 'edit-message absent (only Copy, 👍, 👎, Regenerate, metrics link)', 'v2/J1-2-hover.png');
  // copy
  const before = await page.getByRole('button', { name: 'Copy response' }).last();
  await before.hover(); await before.click({ force: true }); await page.waitForTimeout(500);
  await snap(page, 'J1-3-copied');
  let clip = 'n/a'; try { clip = await page.evaluate(() => navigator.clipboard.readText()); } catch (e) { clip = 'ERR ' + String(e).slice(0, 80); }
  const labelCopied = await page.getByRole('button', { name: 'Copied' }).count();
  const toast = (await body(page)).match(/Response copied|Copied[^\n]*/)?.[0];
  rec('copy: clipboard gets assistant markdown', clip && clip.length > 20 && !/^ERR/.test(clip) ? 'pass' : 'fail', `clip(first 120)=${JSON.stringify(clip.slice(0, 120))}`, 'v2/J1-3-copied.png');
  rec('copy: visible feedback (button label/icon + toast)', labelCopied > 0 || toast ? 'pass' : 'fail', `button "Copied" count=${labelCopied}; toast=${toast}`, 'v2/J1-3-copied.png');
  // user copy: wrong toast
  await page.getByText('V2 J1 actions').first().hover();
  await page.waitForTimeout(400);
  const ucopy = page.getByRole('button', { name: 'Copy response' }).first();
  await ucopy.click({ force: true }); await page.waitForTimeout(500);
  rec('copy user message: toast wording', 'info', `toast text=${(await body(page)).match(/Response copied|Message copied|Copied/)?.[0]}`, '');
  // thumbs: duplicate feedback docs on repeated click
  const up = page.getByRole('button', { name: 'Mark response helpful' }).last();
  await up.click({ force: true }); await page.waitForTimeout(300); await up.click({ force: true }); await page.waitForTimeout(1200);
  await snap(page, 'J1-4-thumbs');
  rec('thumbs up: selected state shown / double-click guard', 'info', `aria-pressed=${await up.getAttribute('aria-pressed')} toasts=${(await body(page)).match(/Thanks|feedback|helpful/gi)?.length ?? 0}`, 'v2/J1-4-thumbs.png');
  // keyboard: tab to action row
  await page.mouse.move(5, 5);
  await composer(page).focus();
  for (let i = 0; i < 4; i++) await page.keyboard.press('Shift+Tab');
  await page.waitForTimeout(400);
  const focused = await page.evaluate(() => document.activeElement?.getAttribute('aria-label') || document.activeElement?.tagName);
  await snap(page, 'J1-5-keyboard-focus');
  rec('action row reachable by keyboard (focus-within reveals)', 'info', `focused after 4x Shift+Tab: ${focused}`, 'v2/J1-5-keyboard-focus.png');
  // touch/no-hover: rule check
  const mq = await page.evaluate(() => matchMedia('(hover: none)').matches);
  rec('action row on touch (no hover): static', 'fail', `row uses group-hover/focus-within only (ChatMessage.tsx:431,445); no (hover:none) fallback, desktop mq hover:none=${mq}`, '');
  // regenerate: append vs replace
  const countUser = async () => (await body(page)).split('V2 J1 actions').length - 1;
  const u0 = await countUser();
  const regen = page.getByRole('button', { name: 'Regenerate response' }).last();
  await regen.click({ force: true });
  await page.waitForTimeout(6000);
  const u1 = await countUser();
  await snap(page, 'J1-6-regenerated');
  rec('regenerate: appends a duplicate user turn instead of replacing', u1 > u0 ? 'fail' : 'pass', `user prompt occurrences ${u0} -> ${u1}`, 'v2/J1-6-regenerated.png');
});

test('J2 retry on failed + double-click send', async ({ page }) => {
  test.setTimeout(150_000);
  await newChat(page, STREAM);
  const reqs = trackReq(page);
  const box = composer(page);
  await box.fill('V2 J2 dbl [[scenario:text_plain]] one');
  await page.getByRole('button', { name: 'Send message' }).dblclick();
  await page.waitForTimeout(8000);
  const n = (await body(page)).split('V2 J2 dbl').length - 1;
  await snap(page, 'J2-1-doubleclick');
  rec('double-click send creates one user message', n <= 1 ? 'pass' : 'fail', `user bubbles=${n}; requests=${reqs.filter((r) => /stream|new_conversation|send_message/.test(r)).join(' ; ')}`, 'v2/J2-1-doubleclick.png');
  // Enter twice quickly
  await box.fill('V2 J2 enter [[scenario:text_plain]] two');
  await box.press('Enter'); await box.press('Enter');
  await page.waitForTimeout(6000);
  rec('Enter pressed twice creates one message', ((await body(page)).split('V2 J2 enter').length - 1) <= 1 ? 'pass' : 'fail', `bubbles=${(await body(page)).split('V2 J2 enter').length - 1}`, '');
  // Retry on stream_interrupt card
  await newChat(page, STREAM);
  await send(page, 'V2 J2 retry [[scenario:stream_interrupt]] go');
  await waitFor(page, /Retry/, 30_000);
  const u0 = (await body(page)).split('V2 J2 retry').length - 1;
  await page.getByRole('button', { name: 'Retry' }).first().click();
  await page.waitForTimeout(6000);
  const u1 = (await body(page)).split('V2 J2 retry').length - 1;
  await snap(page, 'J2-2-retry');
  rec('retry on error card: appends new user turn vs replaces', u1 > u0 ? 'fail' : 'pass', `user prompt occurrences ${u0} -> ${u1}; url=${page.url()}`, 'v2/J2-2-retry.png');
});

test('K tools-off at API boundary (no UI)', async ({ page }) => {
  test.setTimeout(240_000);
  await newChat(page, TOOLS);
  await send(page, 'V2 K1 baseline [[scenario:text_plain]] hello');
  await waitFor(page, /\S/, 5000);
  await page.waitForTimeout(12_000);
  const id = convId(page);
  await snap(page, 'K-1-chat-before-toggle');
  const ui = await page.locator('button[aria-label], [role=switch], [role=menuitem]').evaluateAll((e) => e.map((x) => x.getAttribute('aria-label')).filter(Boolean).join(' | '));
  await page.getByRole('button', { name: 'Conversation actions' }).click().catch(() => {});
  await page.waitForTimeout(500);
  await snap(page, 'K-2-actions-menu');
  const menu = await body(page);
  const uiHasToggle = /tools? (on|off|enabled|disabled)|Disable tools|Use tools/i.test(menu + ui);
  await page.keyboard.press('Escape');
  const set = sh(`bench --site harness.localhost execute huf.ai.agent.chat.set_conversation_tools_enabled --kwargs "{'conversation':'${id}','enabled':0}" 2>&1 | tail -3`);
  const row = sql(`select name,tools_enabled from \`tabAgent Conversation\` where name='${id}'`);
  rec('tools-off: API setter persists tools_enabled=0', /\t0|\b0\b/.test(row) ? 'pass' : 'fail', `${set.trim()} | ${row.trim().replace(/\n/g, ' ')}`, '');
  rec('tools-off: UI exposes toggle / indicator (U-08)', uiHasToggle ? 'pass' : 'fail', 'no control/indicator in header, Conversation actions menu or composer (toggle not built yet; expected gap)', 'v2/K-2-actions-menu.png');
  await page.reload(); await page.waitForLoadState('networkidle').catch(() => {}); await page.waitForTimeout(2000);
  await send(page, 'V2 K2 tools-off [[scenario:tool_single]] add numbers');
  const tl = await timeline(page, 60_000, { answer: /total is 9/, tool: /test_deterministic_add/, na: /not available|isn.t available|unavailable/i, failed: /failed/i }, 700);
  await page.waitForTimeout(3000);
  await snap(page, 'K-3-tools-off-run');
  const calls = sql(`select name,tool_name,status,left(error_message,80) as err from \`tabAgent Tool Call\` where agent_run in (select name from \`tabAgent Run\` where conversation='${id}') order by creation`);
  const runs = sql(`select name,status,left(error_message,100) as err from \`tabAgent Run\` where conversation='${id}' order by creation`);
  rec('tools-off: tool_single scenario run result', 'info', `timeline=${JSON.stringify(tl)} | toolcalls: ${calls.replace(/\n/g, ' / ')} | runs: ${runs.replace(/\n/g, ' / ')}`, 'v2/K-3-tools-off-run.png');
  const t = await body(page);
  rec('tools-off: UI shows nothing about tools disabled (no chip, no notice)', /tools (are )?(off|disabled)|without tools|tools disabled/i.test(t) ? 'pass' : 'fail', `visible tool row=${/test_deterministic_add/.test(t)}`, 'v2/K-3-tools-off-run.png');
  console.log('K calls', calls, runs);
  const stat = sh(`rg -c "tools" logs/huf_e2e_mock.log 2>&1 | tail -1`);
  console.log('K mock log', stat);
  // restore
  sh(`bench --site harness.localhost execute huf.ai.agent.chat.set_conversation_tools_enabled --kwargs "{'conversation':'${id}','enabled':1}" 2>&1 | tail -1`);
});

test('L seeded tools conversation: expand/collapse, running/pending (U-11), hidden actions', async ({ page }) => {
  test.setTimeout(120_000);
  await gotoApp(page, '/chat/e2e-conv-tools');
  await page.waitForTimeout(2500);
  await snap(page, 'L1-seeded-tools-collapsed');
  const txt = await body(page);
  rec('seeded tools conv: status labels present', 'info', (txt.match(/(done|failed|running|pending|waiting|approval)/gi) ?? []).join(','), 'v2/L1-seeded-tools-collapsed.png');
  const rows = page.getByText(/Ran \d+ tools?/);
  const rc = await rows.count();
  for (let i = 0; i < rc; i++) { await rows.nth(i).click().catch(() => {}); await page.waitForTimeout(250); }
  await snap(page, 'L2-seeded-tools-expanded');
  rec('seeded: group expand', 'info', `group rows=${rc}; text after expand=${(await body(page)).replace(/\n+/g, ' ¶ ').slice(200, 900)}`, 'v2/L2-seeded-tools-expanded.png');
  const running = /running|Running|in progress|pending/i.test(await body(page));
  rec('U-11 in-progress/pending tool has visible running state', running ? 'pass' : 'fail', `keyword present=${running}`, 'v2/L2-seeded-tools-expanded.png');
  // actions hidden on tool messages
  const copyN = await page.getByRole('button', { name: 'Copy response' }).count();
  rec('bubble actions on tool-call messages', 'info', `Copy buttons on conv with tool rows=${copyN}`, '');
  await page.setViewportSize({ width: 400, height: 860 }); await page.waitForTimeout(800);
  await snap(page, 'L3-seeded-tools-400');
  await page.setViewportSize({ width: 1440, height: 900 });
});

test('J3 Retry after stream_interrupt: what happens', async ({ page }) => {
  test.setTimeout(150_000);
  const reqs = trackReq(page);
  await newChat(page, STREAM);
  await send(page, 'V2 J3 retry [[scenario:text_plain]] first');
  await waitFor(page, /Sure\.|short|plain/i, 30_000);
  await page.waitForTimeout(2000);
  await send(page, 'V2 J3 fails [[scenario:stream_interrupt]] second');
  await waitFor(page, /Retry/, 30_000);
  await snap(page, 'J3-1-before-retry');
  const mark = reqs.length;
  await page.getByRole('button', { name: 'Retry' }).first().click();
  const tl = await timeline(page, 30_000, { thinking: /Thinking/i, failed: /Agent run failed/, partial: /starts normally/ }, 700);
  await snap(page, 'J3-2-after-retry');
  const t = await body(page);
  rec('Retry on error card: outcome', 'info', `timeline=${JSON.stringify(tl)} user "second" bubbles=${t.split('V2 J3 fails').length - 1}; new requests=${reqs.slice(mark).join(' ; ')}; error card visible=${/Agent run failed/.test(t)}`, 'v2/J3-2-after-retry.png');
});

test('L4 seeded tools conv bottom: in-progress call (U-11)', async ({ page }) => {
  test.setTimeout(90_000);
  await gotoApp(page, '/chat/e2e-conv-tools');
  await page.waitForTimeout(3000);
  await page.evaluate(() => { const els = [...document.querySelectorAll('*')].filter((e) => e.scrollHeight > e.clientHeight + 50 && ['auto', 'scroll'].includes(getComputedStyle(e).overflowY)); els.sort((a, b) => b.scrollHeight - a.scrollHeight)[0].scrollTop = 99999; });
  await page.waitForTimeout(800);
  await snap(page, 'L4-seeded-tools-bottom');
  const t = await body(page);
  rec('seeded in-progress tool call display (bottom of e2e-conv-tools)', 'info', t.slice(t.indexOf('Now add')).replace(/\n+/g, ' ¶ ').slice(0, 400), 'v2/L4-seeded-tools-bottom.png');
});

test('M approved conversation after reload: raw confirmation_result JSON?', async ({ page }) => {
  test.setTimeout(90_000);
  for (const [id, tag] of [['o2hi4ggakd', 'approved'], ['onijcpiu3v', 'denied']] as const) {
    await gotoApp(page, `/chat/${id}`);
    await page.waitForTimeout(2500);
    await snap(page, `M-${tag}-reloaded`);
    const t = await body(page);
    rec(`${tag} approval after reload: internal confirmation_result JSON leaked into transcript`, /confirmation_result/.test(t) ? 'fail' : 'pass', `contains raw JSON=${/confirmation_result/.test(t)}; card state=${(await page.getByTestId('tool-confirmation-card').innerText().catch(() => 'no card')).replace(/\n+/g, ' | ')}`, `v2/M-${tag}-reloaded.png`);
  }
});
