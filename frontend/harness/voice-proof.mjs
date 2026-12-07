/* DeskAI live voice evidence harness. Not shipped.
 *
 * Serves the real Desk bundle (huf/public/js/huf_deskai.bundle.js and its CSS) in headless Chrome with
 * fake media flags, a scripted Frappe API, and a FAKE relay that speaks the sidecar wire protocol. The
 * mic leg is real (Chrome feeds a WAV file through getUserMedia, the page captures and uploads it); the
 * relay's replies, proposals and drops are scripted. No voice engine or Frappe server is involved.
 *
 *   HARNESS_MODULES=/path/to/frontend node harness/voice-proof.mjs <outDir>
 */
import { createRequire } from 'node:module';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(`${process.env.HARNESS_MODULES || path.join(here, '..')}/`);
const { chromium } = require('playwright-core');
const { WebSocketServer } = require('ws');

const out = path.resolve(process.argv[2] || 'voice-evidence');
fs.mkdirSync(out, { recursive: true });
const root = path.resolve(here, '../..');
const js = fs.readFileSync(path.join(root, 'huf/public/js/huf_deskai.bundle.js'), 'utf8');
const css = fs.readFileSync(path.join(root, 'huf/public/css/huf_deskai.bundle.css'), 'utf8');
const MODIFIED = '2026-01-01 10:00:00';

// 3 s, 48 kHz mono 16-bit tone: what Chrome's fake microphone will "say".
const wavPath = path.join(out, 'fake-mic.wav');
{
  const rate = 48000;
  const n = rate * 3;
  const data = Buffer.alloc(n * 2);
  for (let i = 0; i < n; i += 1) data.writeInt16LE(Math.round(Math.sin((2 * Math.PI * 330 * i) / rate) * 9000), i * 2);
  const head = Buffer.alloc(44);
  head.write('RIFF', 0); head.writeUInt32LE(36 + data.length, 4); head.write('WAVEfmt ', 8);
  head.writeUInt32LE(16, 16); head.writeUInt16LE(1, 20); head.writeUInt16LE(1, 22); head.writeUInt32LE(rate, 24);
  head.writeUInt32LE(rate * 2, 28); head.writeUInt16LE(2, 32); head.writeUInt16LE(16, 34); head.write('data', 36);
  head.writeUInt32LE(data.length, 40);
  fs.writeFileSync(wavPath, Buffer.concat([head, data]));
}

const api = [];
const relay = { sockets: new Map(), bytes: 0, sample: [], seq: new Map(), cancels: 0, sessions: 0, ctx: new Set() };
let hold = null;
let denied = false;

const page = (theme) => `<!doctype html><html lang="en" data-theme="${theme}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Desk · Module Def Claims</title>
<style>
:root{--card-bg:#fbfcfa;--control-bg:#eef0ec;--text-color:#20252b;--text-muted:#65707b;--border-color:#cdd2d6;--bg-color:#f4f5f4}
:root[data-theme=dark]{--card-bg:#1d2125;--control-bg:#272c31;--text-color:#e8ebee;--text-muted:#9aa4ae;--border-color:#3a4148;--bg-color:#14171a}
body{margin:0;background:var(--bg-color);color:var(--text-color);font:14px/1.5 -apple-system,"Segoe UI",sans-serif}
.nav{background:var(--card-bg);border-bottom:1px solid var(--border-color);padding:14px 24px;font-weight:600}
.form{max-width:760px;margin:24px;background:var(--card-bg);border:1px solid var(--border-color);padding:18px}
.form h1{font-size:20px;margin:0 0 6px}.form p{color:var(--text-muted)}
</style><style>${css}</style></head><body>
<div class="nav">Desk · Module Def</div>
<div class="form"><h1>Claims</h1><p>Module Def · Revision ${MODIFIED}</p></div>
<script>
window.cur_frm={doctype:'Module Def',doc:{name:'Claims',modified:'${MODIFIED}'},is_dirty:()=>false,has_perm:()=>true};
window.frappe={boot:{site_name:'harness.test'},session:{user:'admin@example.com'},csrf_token:'t',
  get_route:()=>['Form','Module Def','Claims'],router:{on:()=>{}},model:{can_create:()=>true}};
</script><script>${js}</script></body></html>`;

const review = () => ({
  version: 1, approval_id: 'text-approval', module: 'Claims', module_revision: MODIFIED, page_name: 'claim-queue',
  title: 'Claim queue', island: 'claims.queue', roles: ['System Manager'], route: '/app/claim-queue',
});

async function handle(method, body) {
  switch (method) {
    case 'huf.ai.deskai.runtime_api.bootstrap':
      return {
        settings: {
          version: 1, enabled: true, default_agent: 'Desk Assistant', allowed_actions: ['desk_page_register'],
          launcher_position: 'Bottom Right', launcher_style: 'Icon + Label', voice_enabled: true,
        },
        context: body.context,
      };
    case 'huf.ai.deskai.page_action_api.check_desk_page_eligibility':
      return denied
        ? { version: 1, eligible: false, denied: [{ code: 'administrator_required', message: 'x' }, { code: 'developer_mode_off', message: 'y' }] }
        : { version: 1, eligible: true, denied: [] };
    case 'huf.ai.deskai.page_action_api.propose_desk_page': return review();
    case 'huf.ai.deskai.page_action_api.confirm_desk_page':
      return { ...review(), status: 'registered_verified', verified: { route: '/app/claim-queue' } };
    case 'huf.ai.voice.api.start_session': {
      if (hold) await hold;
      relay.sessions += 1;
      return {
        engine: 'litellm_realtime', session_id: `s${relay.sessions}`, sidecar_ws_path: `/voice/realtime/s${relay.sessions}`,
        conversation_id: 'CONV-0001',
      };
    }
    case 'huf.ai.deskai.voice_actions.set_context':
      if (!relay.sockets.has(body.session_id)) throw Object.assign(new Error('not open'), { type: 'PermissionError' });
      relay.ctx.add(body.session_id);
      return { version: 1, context_id: body.context.context_id };
    case 'huf.ai.deskai.voice_actions.report_state':
    case 'huf.ai.deskai.voice_actions.stop_session': return { version: 1 };
    default: throw Object.assign(new Error(`unhandled ${method}`), { type: 'ValidationError' });
  }
}

let theme = 'light';
const server = http.createServer((req, res) => {
  if (req.method === 'GET') { res.setHeader('content-type', 'text/html'); return res.end(page(theme)); }
  let raw = '';
  req.on('data', (chunk) => { raw += chunk; });
  req.on('end', async () => {
    const method = decodeURIComponent(req.url.split('/api/method/')[1] || '');
    const body = raw ? JSON.parse(raw) : {};
    api.push({ method, body });
    try {
      const message = await handle(method, body);
      res.setHeader('content-type', 'application/json');
      res.end(JSON.stringify({ message }));
    } catch (error) {
      res.statusCode = 417;
      res.end(JSON.stringify({ exc_type: error.type || 'ValidationError', exc: String(error) }));
    }
  });
});
const wss = new WebSocketServer({ noServer: true });
server.on('upgrade', (req, socket, head) => {
  const id = req.url.split('/voice/realtime/')[1];
  wss.handleUpgrade(req, socket, head, (ws) => {
    relay.sockets.set(id, ws);
    relay.seq.set(id, 0);
    ws.on('message', (data, isBinary) => {
      if (isBinary) {
        relay.bytes += data.length;
        if (relay.sample.length < 40) relay.sample.push(data);
      } else if (JSON.parse(data.toString()).type === 'response.cancel') relay.cancels += 1;
    });
    ws.on('close', () => relay.sockets.delete(id));
  });
});

const current = () => [...relay.sockets.entries()].pop();
const send = (frame) => current()?.[1].send(typeof frame === 'string' ? frame : JSON.stringify(frame));
const state = (value) => {
  const [id] = current();
  const seq = relay.seq.get(id) + 1;
  relay.seq.set(id, seq);
  send({ type: 'huf.deskai.voice_state', version: 1, session_id: id, sequence: seq, state: value });
};
const tone = () => {
  const pcm = Buffer.alloc(24000 * 2 * 0.4);
  for (let i = 0; i < pcm.length / 2; i += 1) pcm.writeInt16LE(Math.round(Math.sin((2 * Math.PI * 220 * i) / 24000) * 6000), i * 2);
  return pcm;
};
const proposal = (callId) => {
  const [id] = current();
  send({
    type: 'huf.deskai.proposal', version: 1, session_id: id, call_id: callId, approval_id: `voice-${callId}`,
    requires_on_screen_confirmation: true,
    action: {
      version: 1, kind: 'desk_page_register', target: { doctype: 'Module Def', docname: 'Claims' },
      expected_revision: MODIFIED, context_id: 'x', idempotency_key: `voice:${id}:${callId}`,
      args: { module: 'Claims', page_name: 'claim-queue', title: 'Claim queue', island: 'claims.queue', roles: ['System Manager'] },
    },
  });
};

const results = [];
const check = (name, ok, detail = '') => { results.push({ name, ok: !!ok, detail }); console.log(`${ok ? 'PASS' : 'FAIL'} ${name} ${detail}`); };
const count = (suffix) => api.filter((call) => call.method.endsWith(suffix)).length;
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
const url = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch({
  executablePath: process.env.CHROME || '/usr/bin/google-chrome',
  headless: true,
  args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', `--use-file-for-fake-audio-capture=${wavPath}`, '--autoplay-policy=no-user-gesture-required'],
});

const sizes = [['1440', { width: 1440, height: 900 }], ['390', { width: 390, height: 844 }]];
let first = true;
for (const [sizeName, viewport] of sizes) {
  for (const mode of ['light', 'dark']) {
    theme = mode;
    denied = false;
    api.length = 0;
    relay.bytes = 0; relay.sample = []; relay.cancels = 0; relay.sessions = 0; relay.ctx.clear();
    const context = await browser.newContext({ viewport, permissions: ['microphone'], colorScheme: mode });
    const tab = await context.newPage();
    const errors = [];
    tab.on('pageerror', (error) => errors.push(String(error)));
    const shot = (name) => tab.screenshot({ path: path.join(out, `voice-${sizeName}-${mode}-${name}.png`) });
    const text = (selector) => tab.locator(selector).first().innerText();
    const stateIs = async (label) => {
      await tab.waitForFunction((want) => document.querySelector('.huf-deskai-voice-state')?.textContent === want, label, { timeout: 8000 });
    };
    const tag = `[${sizeName} ${mode}]`;

    await tab.goto(url);
    await tab.locator('.huf-deskai-launcher').click();
    await tab.locator('.huf-deskai-voice').waitFor();

    // connecting: hold start_session so the state is observable
    let release;
    hold = new Promise((resolve) => { release = resolve; });
    await tab.getByRole('button', { name: 'Start voice' }).click();
    await stateIs('Connecting');
    check(`${tag} connecting is announced`, (await text('.huf-deskai-sr')) === 'Connecting to voice.');
    await shot('connecting');
    hold = null; release();

    await tab.waitForFunction(() => !document.querySelector('.huf-deskai-voice-controls button[aria-pressed]')?.disabled, null, { timeout: 8000 });
    state('listening');
    await stateIs('Listening');
    check(`${tag} context bound before mic`, relay.ctx.has('s1'));
    check(`${tag} start_session targeted the default agent`, api.find((c) => c.method.endsWith('start_session'))?.body.agent === 'Desk Assistant');
    await shot('listening');

    // real mic -> relay
    await sleep(1500);
    let rms = 0;
    const samples = Buffer.concat(relay.sample);
    const ints = new Int16Array(samples.buffer, samples.byteOffset, Math.floor(samples.length / 2));
    for (const v of ints) rms += v * v;
    rms = Math.sqrt(rms / Math.max(ints.length, 1));
    check(`${tag} fake microphone audio reached the relay`, relay.bytes > 20000 && rms > 500, `bytes=${relay.bytes} rms=${rms.toFixed(0)}`);

    // live response: transcript + audio back
    send({ type: 'conversation.item.input_audio_transcription.completed', item_id: 'u1', transcript: 'What is the status of this module?' });
    state('speaking');
    send({ type: 'response.audio_transcript.delta', delta: 'This module has no registered Desk page yet. ' });
    send({ type: 'response.audio_transcript.delta', delta: 'I can propose one if you want.' });
    send(tone());
    await stateIs('Speaking');
    check(`${tag} transcript is live`, (await text('.huf-deskai-voice-log')).includes('I can propose one'));
    await shot('speaking');

    // interrupt
    await tab.getByRole('button', { name: 'Interrupt the assistant' }).click();
    await stateIs('Interrupted');
    await sleep(200);
    check(`${tag} interrupt cancels the response at the relay`, relay.cancels === 1);
    await shot('interrupted');
    state('listening');
    await stateIs('Listening');

    // mute
    await tab.getByRole('button', { name: 'Mute' }).click();
    await stateIs('Muted');
    const before = relay.bytes;
    await sleep(900);
    check(`${tag} muted sends no audio`, relay.bytes === before, `delta=${relay.bytes - before}`);
    check(`${tag} mute is a toggle button`, (await tab.getByRole('button', { name: 'Unmute' }).getAttribute('aria-pressed')) === 'true');
    await shot('muted');
    await tab.getByRole('button', { name: 'Unmute' }).click();
    await sleep(600);
    check(`${tag} unmute resumes audio`, relay.bytes > before);

    // spoken mutation: proposal opens the review card, nothing happens until confirm
    proposal('call1');
    await tab.getByRole('button', { name: 'Register Desk page' }).waitFor();
    check(`${tag} proposal opened the review card`, (await text('.huf-deskai-action')).includes('/app/claim-queue'));
    await sleep(500);
    check(`${tag} nothing confirmed from speech alone`, count('confirm_desk_page') === 0);
    await shot('proposal');

    // disconnect mid-proposal invalidates it
    relay.sockets.get('s1').terminate();
    await stateIs('Disconnected');
    await tab.locator('.huf-deskai-action .huf-deskai-publish-error').waitFor({ state: 'visible' });
    check(`${tag} mid-proposal disconnect invalidated the card`,
      (await tab.getByRole('button', { name: 'Register Desk page' }).isHidden()) && (await text('.huf-deskai-action')).includes('no longer valid'));
    check(`${tag} disconnected is announced`, (await text('.huf-deskai-sr')) === 'Disconnected.');
    await shot('disconnected');

    // recovery: same conversation, new session, listening again
    await tab.getByRole('button', { name: 'Start voice again' }).click();
    await tab.waitForFunction(() => !document.querySelector('.huf-deskai-voice-controls button[aria-pressed]')?.disabled, null, { timeout: 8000 });
    state('listening');
    await stateIs('Listening');
    const starts = api.filter((c) => c.method.endsWith('start_session'));
    check(`${tag} recovery re-joined the same conversation`, starts.length === 2 && starts[1].body.conversation_id === 'CONV-0001');
    check(`${tag} transcript survived the reconnect`, (await text('.huf-deskai-voice-log')).includes('I can propose one'));

    // explicit approval is the only path to a change
    proposal('call2');
    await tab.getByRole('button', { name: 'Register Desk page' }).waitFor();
    check(`${tag} second proposal still unconfirmed`, count('confirm_desk_page') === 0);
    await tab.getByRole('button', { name: 'Register Desk page' }).click();
    await tab.getByText('registered and verified').waitFor();
    check(`${tag} explicit click confirmed exactly once`, count('confirm_desk_page') === 1);

    // denied state while voice is live
    denied = true;
    await tab.reload();
    await tab.locator('.huf-deskai-launcher').click();
    await tab.locator('.huf-deskai-denied:not([hidden])').waitFor();
    await shot('denied');
    check(`${tag} denied card blocks review`, await tab.getByRole('button', { name: 'Review Desk page' }).isDisabled());

    // keyboard reach
    await tab.getByRole('button', { name: 'Start voice' }).focus();
    check(`${tag} controls are real buttons reachable by keyboard`, (await tab.locator('.huf-deskai-voice-controls button:not([hidden])').count()) >= 1);
    if (sizeName === '390') {
      const box = await tab.getByRole('button', { name: 'Start voice' }).boundingBox();
      check(`${tag} touch target is at least 44px`, box.height >= 44, `h=${box.height}`);
    }
    check(`${tag} no uncaught page errors`, errors.length === 0, errors.join('|'));
    await context.close();
    first = false;
  }
}
await browser.close();
server.close();
fs.writeFileSync(path.join(out, 'voice-proof.json'), JSON.stringify({ results, apiSample: api.slice(0, 20) }, null, 2));
const failed = results.filter((item) => !item.ok);
console.log(`${results.length - failed.length}/${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);
