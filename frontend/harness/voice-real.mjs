/* DeskAI voice against the REAL engine. Not shipped.
 *
 * Drives a real Frappe Desk page in headless Chrome (fake microphone fed a TTS speech wav) against a real
 * bench + the real voice sidecar + OpenAI Realtime. A small reverse proxy fronts the bench (HTTP) and the
 * sidecar (WebSocket /voice/realtime) on one origin, and records every frame for the evidence.
 *
 *   HARNESS_MODULES=/path/to/frontend VR_OUT=dir VR_WAV_DIR=dir node voice-real.mjs <scenario|all>
 */
import { createRequire } from 'node:module';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(`${process.env.HARNESS_MODULES || path.join(here, '..')}/`);
const { chromium } = require('playwright-core');
const { WebSocketServer, WebSocket } = require('ws');

const out = path.resolve(process.env.VR_OUT || 'voice-real-out');
const wavDir = path.resolve(process.env.VR_WAV_DIR || '.');
const BENCH = Number(process.env.VR_WEB || 8100);
const SIDECAR = Number(process.env.VR_SIDECAR || 8091);
const SITE = 'vr.localhost';
const PWD = process.env.VR_PWD || 'vr-test-pass-1';
fs.mkdirSync(out, { recursive: true });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// ---- proxy + recorder --------------------------------------------------------------------------
const rec = { ws: [], log: [] };
const ASSETS = process.env.VR_ASSETS || `${process.env.HOME}/rts/frappe/benches/vr/sites/assets`;
const MIME = { '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png', '.woff2': 'font/woff2', '.map': 'application/json' };
// gunicorn does not serve /assets (bench start does); do it here like nginx would.
let deskHtml = '';
const proxy = http.createServer((req, res) => {
  if (req.method === 'GET' && req.url.startsWith('/__desk')) { res.writeHead(200, { 'content-type': 'text/html' }); return res.end(deskHtml); }
  if (req.method === 'GET' && req.url.startsWith('/assets/')) {
    const file = path.join(ASSETS, decodeURIComponent(req.url.slice(8).split('?')[0]));
    if (file.startsWith(ASSETS) && fs.existsSync(file) && fs.statSync(file).isFile()) {
      res.writeHead(200, { 'content-type': MIME[path.extname(file)] || 'application/octet-stream' });
      return fs.createReadStream(file).pipe(res);
    }
  }
  const up = http.request({ host: '127.0.0.1', port: BENCH, method: req.method, path: req.url, headers: { ...req.headers, host: SITE } }, (r) => {
    res.writeHead(r.statusCode, r.headers);
    r.pipe(res);
  });
  up.on('error', () => { res.statusCode = 502; res.end(); });
  req.pipe(up);
});
const wss = new WebSocketServer({ noServer: true });
proxy.on('upgrade', (req, socket, head) => {
  if (!req.url.startsWith('/voice/realtime/')) return socket.destroy();
  wss.handleUpgrade(req, socket, head, (browser) => {
    const entry = { id: req.url.split('/voice/realtime/')[1], browser, in: [], out: [], inBytes: 0, outBytes: 0, t0: Date.now(), closed: null, upstream: null };
    rec.ws.push(entry);
    const upstream = new WebSocket(`ws://127.0.0.1:${SIDECAR}${req.url}`);
    entry.upstream = upstream;
    const pending = [];
    upstream.on('open', () => pending.splice(0).forEach(([d, b]) => upstream.send(d, { binary: b })));
    browser.on('message', (data, isBinary) => {
      if (isBinary) { entry.inBytes += data.length; entry.inChunks = (entry.inChunks || 0) + 1; entry.firstChunk ||= Date.now(); entry.lastChunk = Date.now(); } else entry.in.push({ t: Date.now() - entry.t0, text: data.toString() });
      if (upstream.readyState === 1) upstream.send(data, { binary: isBinary }); else pending.push([data, isBinary]);
    });
    upstream.on('message', (data, isBinary) => {
      if (isBinary) { entry.outBytes += data.length; (entry.audio ||= []).push(Buffer.from(data)); } else {
        const text = data.toString();
        entry.out.push({ t: Date.now() - entry.t0, text });
      }
      if (browser.readyState === 1) browser.send(data, { binary: isBinary });
    });
    upstream.on('close', (code, reason) => { entry.closed = { side: 'sidecar', code, reason: reason.toString() }; browser.close(1000); });
    upstream.on('error', () => {});
    browser.on('close', () => { entry.closed ||= { side: 'browser' }; upstream.close(); });
  });
});
await new Promise((resolve) => proxy.listen(0, '127.0.0.1', resolve));
const base = `http://127.0.0.1:${proxy.address().port}`;

// ---- results -----------------------------------------------------------------------------------
const results = [];
const check = (name, ok, detail = '') => { results.push({ name, ok: !!ok, detail: String(detail) }); console.log(`${ok ? 'PASS' : 'FAIL'} ${name} ${detail}`); };
const events = (entry, dir = 'out') => entry[dir].map((frame) => { try { return JSON.parse(frame.text); } catch { return {}; } });
const types = (entry, dir = 'out') => events(entry, dir).map((e) => e.type);
const transcriptOf = (entry, dir = 'out') => events(entry, dir)
  .filter((e) => (dir === 'out' ? /input_audio_transcription\.completed/ : /^$/).test(e.type || '')).map((e) => e.transcript).join(' ');
const agentSaid = (entry) => events(entry).filter((e) => /audio_transcript\.done$/.test(e.type || '')).map((e) => e.transcript).join(' ');

function wavFile(pcm, rate, file) {
  const head = Buffer.alloc(44);
  head.write('RIFF', 0); head.writeUInt32LE(36 + pcm.length, 4); head.write('WAVEfmt ', 8);
  head.writeUInt32LE(16, 16); head.writeUInt16LE(1, 20); head.writeUInt16LE(1, 22); head.writeUInt32LE(rate, 24);
  head.writeUInt32LE(rate * 2, 28); head.writeUInt16LE(2, 32); head.writeUInt16LE(16, 34); head.write('data', 36);
  head.writeUInt32LE(pcm.length, 40);
  fs.writeFileSync(file, Buffer.concat([head, pcm]));
}

// ---- browser helpers ---------------------------------------------------------------------------
async function open(wav, name) {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME || undefined,
    headless: true,
    args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream',
      `--use-file-for-fake-audio-capture=${path.join(wavDir, wav)}%noloop`, '--autoplay-policy=no-user-gesture-required'],
  });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, permissions: ['microphone'] });
  const login = await context.request.post(`${base}/api/method/login`, { form: { usr: 'Administrator', pwd: PWD } });
  if (!login.ok()) throw new Error(`login failed ${login.status()}`);
  const tab = await context.newPage();
  const errors = [];
  tab.on('pageerror', (error) => errors.push(String(error)));
  if (process.env.VR_DEBUG) { tab.on('console', (m) => console.log('console', m.type(), m.text().slice(0, 200))); tab.on('requestfailed', (r) => console.log('reqfail', r.url().slice(0, 150), r.failure()?.errorText)); tab.on('response', (r) => { if (r.status() >= 400) console.log('http', r.status(), r.url().slice(0, 150)); }); }
  const api = async (method, params = {}) => (await (await context.request.get(`${base}/api/method/${method}`, { params })).json()).message;
  const list = async (doctype, filters, fields = ['name']) => (await (await context.request.get(`${base}/api/resource/${encodeURIComponent(doctype)}`,
    { params: { filters: JSON.stringify(filters), fields: JSON.stringify(fields), limit_page_length: 50 } })).json()).data || [];
  tab.on('response', async (r) => { if (/voice_actions|propose_|confirm_/.test(r.url())) { let b = ''; try { b = (await r.text()).slice(0, 160); } catch { /* closed */ } rec.log.push({ url: r.url().split('/method/')[1], status: r.status(), body: b }); } });
  const t0 = new Date(Date.now() - 2000).toISOString().replace('T', ' ').slice(0, 19);
  const approvals = (kind = 'web_page_create') => list('Huf DeskAI Action Approval', [['action_kind', '=', kind], ['creation', '>', t0]], ['name', 'status', 'idempotency_key']);
  const shot = (label) => tab.screenshot({ path: path.join(out, `voice-real-${name}-${label}.png`) });
  const stateText = () => tab.locator('.huf-deskai-voice-state').first().innerText().catch(() => '');
  const stateIs = (label, timeout = 30000) => tab.waitForFunction((want) => document.querySelector('.huf-deskai-voice-state')?.textContent === want, label, { timeout });
  return { browser, context, tab, errors, api, list, approvals, shot, stateText, stateIs };
}

// The full Frappe v16 Desk shell reload-loops in this headless rts setup (asset cache check), so the page chrome is a
// thin stand-in that loads the REAL shipped bundle + css. Everything it talks to is real: the logged-in session and
// csrf token, the Web Template record and its revision, every /api/method call, and the voice WebSocket.
async function desk(h) {
  const doc = (await (await h.context.request.get(`${base}/api/resource/Web%20Template/Hello%20Section`)).json()).data;
  const home = await (await h.context.request.get(`${base}/desk`)).text();
  const csrf = (home.match(/csrf_token\s*[=:]\s*["']([^"']+)["']/) || [])[1];
  if (!csrf) throw new Error('no csrf token in /desk');
  const js = fs.readFileSync(path.join(path.resolve(here, '../..'), 'huf/public/js/huf_deskai.bundle.js'), 'utf8');
  deskHtml = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Web Template Hello Section</title>
<link rel="stylesheet" href="/assets/huf/css/huf_deskai.bundle.css">
<style>body{margin:0;background:#f4f5f4;color:#20252b;font:14px/1.5 -apple-system,"Segoe UI",sans-serif}.nav{background:#fff;border-bottom:1px solid #cdd2d6;padding:14px 24px;font-weight:600}
.form{max-width:760px;margin:24px;background:#fff;border:1px solid #cdd2d6;padding:18px}.form h1{font-size:20px;margin:0 0 6px}</style></head><body>
<div class="nav">Desk · Web Template</div><div class="form"><h1>${doc.name}</h1><p>Web Template · ${doc.type} · Revision ${doc.modified}</p></div>
<script>
window.cur_frm={doctype:'Web Template',doc:${JSON.stringify(doc)},is_dirty:()=>false,has_perm:()=>true};
window.frappe={boot:{site_name:'${SITE}'},session:{user:'Administrator'},csrf_token:'${csrf}',
 get_route:()=>['Form','Web Template','Hello Section'],router:{on:()=>{}},model:{can_create:()=>true}};
</script><script>${js}</script></body></html>`;
  await h.tab.goto(`${base}/__desk`, { waitUntil: 'domcontentloaded' });
  await h.tab.locator('.huf-deskai-launcher').waitFor({ timeout: 30000 });
  await h.tab.locator('.huf-deskai-launcher').click();
  await h.tab.locator('.huf-deskai-voice').waitFor({ timeout: 30000 });
}
const startVoice = async (h, label = 'Start voice') => {
  await h.tab.getByRole('button', { name: label }).click();
  await h.tab.waitForFunction(() => !document.querySelector('.huf-deskai-voice-controls button[aria-pressed]')?.disabled, null, { timeout: 90000 });
};

// ---- scenarios ---------------------------------------------------------------------------------
const scenarios = {
  // A: speech -> live transcript -> proposal (nothing applied) -> mid-proposal disconnect -> recovery
  async proposal_disconnect() {
    const h = await open('w1.wav', 'A');
    const T = 'A';
    try {
      await desk(h);
      await h.shot('panel');
      const pagesBefore = (await h.list('Web Page', [['route', '=', 'hello']])).length;
      await startVoice(h);
      const ws = rec.ws.at(-1);
      check(`${T} websocket opened via sidecar and session is live`, ws && !ws.closed, JSON.stringify(ws?.closed || {}));
      await h.shot('connected');
      // speech is at t=2.5s of the wav; wait for the proposal frame
      const deadline = Date.now() + 60000;
      while (Date.now() < deadline && !types(ws).includes('huf.deskai.proposal')) await sleep(500);
      await sleep(1500);
      const heard = transcriptOf(ws);
      check(`${T} input transcription arrived (user speech heard)`, /web page/i.test(heard) && /hello/i.test(heard), JSON.stringify(heard));
      check(`${T} live transcript shown in panel`, (await h.tab.locator('.huf-deskai-voice-log').innerText()).toLowerCase().includes('web page'));
      check(`${T} (info) agent audio frames in this turn (the model may call the tool without speaking)`, true, `bytes=${ws.outBytes}`);
      check(`${T} mic audio reached the engine`, ws.inBytes > 20000, `bytes=${ws.inBytes}`);
      // 24 kHz: browser capture should be ~48000 bytes per second of open mic
      const bps = ws.inBytes / Math.max((ws.lastChunk - ws.firstChunk) / 1000, 1);
      check(`${T} capture rate is 24 kHz PCM16 (~48000 B/s, not 32000)`, bps > 40000 && bps < 56000, `bytesPerSec=${bps.toFixed(0)} chunks=${ws.inChunks}`);
      const proposals = events(ws).filter((e) => e.type === 'huf.deskai.proposal');
      check(`${T} spoken request produced a huf.deskai.proposal`, proposals.length >= 1, proposals.length ? JSON.stringify(proposals[0].action) : `types=${[...new Set(types(ws))].join(',')} agent=${agentSaid(ws)}`);
      if (!proposals.length) { await h.shot('no-proposal'); return h; }
      await h.tab.getByRole('button', { name: /Create (unpublished )?Web Page|Create and publish Web Page/ }).waitFor({ timeout: 20000 }).catch(() => {});
      await sleep(1000);
      await h.shot('proposal');
      const approvals = await h.approvals();
      const voiceApprovals = approvals.filter((a) => String(a.idempotency_key).startsWith('voice:'));
      check(`${T} voice approval issued and Pending (nothing applied)`, voiceApprovals.length >= 1 && voiceApprovals.every((a) => a.status === 'Pending'), JSON.stringify(voiceApprovals.map((a) => a.status)));
      check(`${T} no Web Page created from speech alone`, (await h.list('Web Page', [['route', '=', 'hello']])).length === pagesBefore);
      const cardText = await h.tab.locator('.huf-deskai-action').first().innerText().catch(() => '');
      check(`${T} proposal opened the review card with the spoken values`, /hello/i.test(cardText), cardText.slice(0, 160).replace(/\n/g, ' | '));
      const textApprovals = approvals.filter((a) => !String(a.idempotency_key).startsWith('voice:'));
      check(`${T} card re-proposes through the text path (a second approval, the one the user confirms)`, textApprovals.length >= 1, `text=${textApprovals.length} voice=${voiceApprovals.length}`);
      // mid-proposal disconnect
      ws.browser.terminate();
      await h.stateIs('Disconnected', 15000).catch(() => {});
      await sleep(1500);
      await h.shot('disconnected');
      check(`${T} disconnected is announced`, (await h.stateText()) === 'Disconnected');
      const after = await h.approvals();
      check(`${T} mid-proposal disconnect invalidated every approval (voice-issued and card-issued) server-side`,
        after.length >= 2 && after.every((a) => a.status === 'Invalidated'), JSON.stringify(after.map((a) => [String(a.idempotency_key).slice(0, 6), a.status])));
      const cardAfter = await h.tab.locator('.huf-deskai-action').first().innerText().catch(() => '');
      check(`${T} card shows the proposal is no longer valid`, /no longer valid/i.test(cardAfter), cardAfter.slice(0, 160).replace(/\n/g, ' | '));
      check(`${T} confirm unavailable after disconnect`, await h.tab.getByRole('button', { name: /Create (unpublished )?Web Page|Create and publish Web Page/ }).isHidden());
      // recovery
      const starts = rec.ws.length;
      await startVoice(h, 'Start voice again');
      await sleep(2500);
      await h.shot('recovered');
      check(`${T} recovery opened a new engine session`, rec.ws.length === starts + 1 && !rec.ws.at(-1).closed, JSON.stringify(rec.ws.at(-1)?.closed || {}));
      check(`${T} transcript survived the reconnect`, (await h.tab.locator('.huf-deskai-voice-log').innerText()).toLowerCase().includes('web page'));
      await h.tab.getByRole('button', { name: 'Stop voice' }).click().catch(() => {});
      check(`${T} no uncaught page errors`, h.errors.length === 0, h.errors.join('|'));
    } catch (error) { check(`${T} scenario completed`, false, String(error).slice(0, 300)); await h.shot('error').catch(() => {}); }
    return h;
  },

  // B: speech -> proposal -> explicit on-screen confirmation -> page created exactly once
  async confirm() {
    const h = await open('w1.wav', 'B');
    const T = 'B';
    try {
      await desk(h);
      await startVoice(h);
      const ws = rec.ws.at(-1);
      const deadline = Date.now() + 60000;
      while (Date.now() < deadline && !types(ws).includes('huf.deskai.proposal')) await sleep(500);
      await sleep(2000);
      const button = h.tab.getByRole('button', { name: /Create (unpublished )?Web Page|Create and publish Web Page/ });
      await button.waitFor({ timeout: 20000 });
      check(`${T} no Web Page before confirmation`, (await h.list('Web Page', [['route', '=', 'hello']])).length === 0);
      await h.shot('card');
      await button.click();
      await h.tab.getByText(/created and/).waitFor({ timeout: 20000 });
      await sleep(1000);
      await h.shot('confirmed');
      const pages = await h.list('Web Page', [['route', '=', 'hello']], ['name', 'title', 'published']);
      check(`${T} explicit click created exactly one Web Page`, pages.length === 1, JSON.stringify(pages));
      const approvals = await h.approvals();
      check(`${T} approval statuses after confirm`, true, JSON.stringify(approvals.map((a) => [String(a.idempotency_key).slice(0, 6), a.status])));
      await h.tab.getByRole('button', { name: 'Stop voice' }).click().catch(() => {});
    } catch (error) { check(`${T} scenario completed`, false, String(error).slice(0, 300)); await h.shot('error').catch(() => {}); }
    return h;
  },

  // C: long answer -> interrupt; D: mute
  async interrupt() {
    const h = await open('w2.wav', 'C');
    const T = 'C';
    try {
      await desk(h);
      await startVoice(h);
      const ws = rec.ws.at(-1);
      await h.stateIs('Speaking', 60000).catch(() => {});
      check(`${T} engine speaks (Speaking state, audio frames)`, (await h.stateText()) === 'Speaking' && ws.outBytes > 0, `state=${await h.stateText()} bytes=${ws.outBytes}`);
      await sleep(800);
      await h.shot('speaking');
      const before = ws.outBytes;
      const t = Date.now();
      await h.tab.getByRole('button', { name: 'Interrupt the assistant' }).click();
      await sleep(300);
      check(`${T} response.cancel reached the engine`, ws.in.some((f) => /"response.cancel"/.test(f.text)));
      await h.stateIs('Interrupted', 5000).catch(() => {});
      await h.shot('interrupted');
      await sleep(1500);
      const settled = ws.outBytes;
      await sleep(3000);
      // the engine streams faster than real time, so audio already in flight lands right after the cancel; it must then stop
      check(`${T} engine audio stops after interrupt (no growth in the 3 s after it settled)`, ws.outBytes === settled, `inflight=${settled - before} later=${ws.outBytes - settled}`);
      check(`${T} (info) response.done status`, true, JSON.stringify(events(ws).filter((e) => e.type === 'response.done').map((e) => e.response?.status)));
      // save received audio for the format check
      if (ws.audio) wavFile(Buffer.concat(ws.audio), 24000, path.join(out, 'voice-real-agent-24k.wav'));
      await h.tab.getByRole('button', { name: 'Stop voice' }).click().catch(() => {});
      check(`${T} no uncaught page errors`, h.errors.length === 0, h.errors.join('|'));
    } catch (error) { check(`${T} scenario completed`, false, String(error).slice(0, 300)); await h.shot('error').catch(() => {}); }
    return h;
  },

  async mute() {
    const h = await open('w1.wav', 'D');
    const T = 'D';
    try {
      await desk(h);
      await startVoice(h);
      const ws = rec.ws.at(-1);
      await h.tab.getByRole('button', { name: 'Mute' }).click(); // before the speech starts at 2.5 s
      await h.stateIs('Muted', 5000).catch(() => {});
      await h.shot('muted');
      const b0 = ws.inBytes;
      await sleep(9000); // the whole request is spoken into the muted mic
      check(`${T} muted sends no audio to the engine`, ws.inBytes === b0, `delta=${ws.inBytes - b0}`);
      check(`${T} muted speech is not transcribed or answered`, !types(ws).includes('conversation.item.input_audio_transcription.completed') && !types(ws).includes('huf.deskai.proposal'), [...new Set(types(ws))].join(','));
      await h.tab.getByRole('button', { name: 'Unmute' }).click();
      await sleep(1500);
      check(`${T} unmute resumes audio`, ws.inBytes > b0, `delta=${ws.inBytes - b0}`);
      await h.shot('unmuted');
      await h.tab.getByRole('button', { name: 'Stop voice' }).click().catch(() => {});
    } catch (error) { check(`${T} scenario completed`, false, String(error).slice(0, 300)); await h.shot('error').catch(() => {}); }
    return h;
  },
};

const wanted = process.argv[2] || 'all';
for (const [name, run] of Object.entries(scenarios)) {
  if (wanted !== 'all' && wanted !== name) continue;
  console.log(`--- ${name}`);
  const h = await run();
  await h?.browser.close().catch(() => {});
}
const dump = rec.ws.map((w) => ({ id: w.id, closed: w.closed, inBytes: w.inBytes, outBytes: w.outBytes, in: w.in.slice(0, 40), out: w.out.filter((f) => !/audio\.delta|output_audio\.delta|audio_transcript\.delta/.test(f.text.slice(0, 80))).slice(0, 120).map((f) => ({ t: f.t, text: f.text.slice(0, 1500) })) }));
fs.writeFileSync(path.join(out, 'voice-real-results.json'), JSON.stringify({ results, api: rec.log, frames: dump }, null, 2));
const failed = results.filter((r) => !r.ok);
console.log(`${results.length - failed.length}/${results.length} checks passed`);
proxy.close();
process.exit(failed.length ? 1 : 0);
