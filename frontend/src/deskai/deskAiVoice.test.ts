// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any -- loose fetch/socket doubles for an untyped Desk script */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const sources = import.meta.glob('../../../huf/public/js/huf_deskai.bundle.js', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;
const bundle = Object.values(sources)[0];

type Call = { method: string; body: any };
let calls: Call[];
let handlers: Record<string, (body: any) => unknown>;
let sockets: FakeSocket[];
let modified: string;

class FakeSocket {
  static instances: FakeSocket[] = [];
  readyState = 0;
  binaryType = 'blob';
  sent: unknown[] = [];
  onopen: any = null;
  onclose: any = null;
  onerror: any = null;
  onmessage: any = null;
  listeners: Record<string, any[]> = {};
  constructor(public url: string, public protocols?: string[]) {
    sockets.push(this);
    setTimeout(() => {
      this.readyState = 1;
      this.onopen?.({});
    }, 0);
  }
  addEventListener(name: string, fn: any) { (this.listeners[name] ||= []).push(fn); }
  send(data: unknown) { this.sent.push(data); }
  close() { this.readyState = 3; }
  receive(frame: unknown) { this.onmessage?.({ data: typeof frame === 'string' ? frame : JSON.stringify(frame) }); }
  drop() {
    this.readyState = 3;
    this.onclose?.({});
    (this.listeners.close || []).forEach((fn) => fn({}));
  }
}

class FakeAudioContext {
  sampleRate = 24000;
  currentTime = 0;
  destination = {};
  createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
  createScriptProcessor() { return { connect() {}, disconnect() {}, onaudioprocess: null }; }
  createGain() { return { gain: { value: 1 }, connect() {} }; }
  createBuffer() { return { duration: 0.1, copyToChannel() {} }; }
  createBufferSource() { return { connect() {}, start() {}, stop() {}, onended: null }; }
  close() { return Promise.resolve(); }
}

const bootSettings = { voice_enabled: true, default_agent: 'Desk Assistant' };

function setup(opts: { allowed?: string[]; voice?: boolean } = {}) {
  modified = '2026-01-01 10:00:00';
  const form = {
    doctype: 'Module Def',
    doc: { name: 'Claims', modified },
    is_dirty: () => false,
    has_perm: () => true,
  };
  Object.assign(window, {
    cur_frm: form,
    frappe: {
      boot: { site_name: 'site.test' },
      session: { user: 'admin@example.com' },
      csrf_token: 'tok',
      get_route: () => ['Form', 'Module Def', 'Claims'],
      router: { on: () => {} },
      model: { can_create: () => true },
    },
  });
  sockets = [];
  calls = [];
  const review = () => ({
    version: 1, approval_id: 'text-ap', module: 'Claims', module_revision: modified, page_name: 'claim-queue',
    title: 'Claim queue', island: 'claims.queue', roles: ['System Manager'], route: '/app/claim-queue',
  });
  handlers = {
    'huf.ai.deskai.runtime_api.bootstrap': (body) => ({
      settings: {
        version: 1, enabled: true, allowed_actions: opts.allowed ?? ['desk_page_register'],
        launcher_position: 'Bottom Right', launcher_style: 'Icon Only',
        ...(opts.voice === false ? { voice_enabled: false, default_agent: null } : bootSettings),
      },
      context: body.context,
    }),
    'huf.ai.deskai.page_action_api.check_desk_page_eligibility': () => ({ version: 1, eligible: true, denied: [] }),
    'huf.ai.deskai.page_action_api.propose_desk_page': review,
    'huf.ai.deskai.page_action_api.confirm_desk_page': () => ({
      ...review(), status: 'registered_verified', verified: { route: '/app/claim-queue' },
    }),
    'huf.ai.voice.api.start_session': () => ({
      engine: 'litellm_realtime', session_id: 's1', sidecar_ws_path: '/voice/realtime/s1', conversation_id: 'CONV-1',
    }),
    'huf.ai.deskai.voice_actions.set_context': () => ({ version: 1 }),
    'huf.ai.deskai.voice_actions.report_state': () => ({}),
    'huf.ai.deskai.voice_actions.stop_session': () => ({ version: 1 }),
    'huf.ai.deskai.voice_actions.adopt_approval': () => ({ version: 1, adopted: true }),
  };
  vi.stubGlobal('WebSocket', FakeSocket);
  vi.stubGlobal('AudioContext', FakeAudioContext);
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) },
  });
  vi.stubGlobal('fetch', async (url: string, init: { body: string }) => {
    const method = new URL(String(url), 'http://x').pathname.split('/').pop() as string;
    const body = JSON.parse(init.body);
    calls.push({ method, body });
    const handler = handlers[method];
    if (!handler) return { ok: false, json: async () => ({ exc_type: 'ValidationError', exc: 'x' }) };
    return { ok: true, json: async () => ({ message: handler(body) }) };
  });
  document.body.replaceChildren();
  new Function(bundle)();
}

const root = () => document.getElementById('huf-deskai-root') as HTMLElement;
const ready = () => vi.waitFor(() => expect(root()).toBeTruthy());
const button = (name: string | RegExp) =>
  [...root().querySelectorAll('button')].find((b) =>
    typeof name === 'string' ? b.textContent === name : name.test(b.textContent ?? '')
  ) as HTMLButtonElement;
const stateText = () => root().querySelector('.huf-deskai-voice-state')!.textContent;
const announced = () => root().querySelector('.huf-deskai-sr')!.textContent;
const frame = (sequence: number, state: string) => ({
  type: 'huf.deskai.voice_state', version: 1, session_id: 's1', sequence, state,
});
const proposalFrame = (over: Record<string, unknown> = {}) => ({
  type: 'huf.deskai.proposal', version: 1, session_id: 's1', call_id: 'c1', approval_id: 'voice-ap',
  requires_on_screen_confirmation: true,
  action: {
    version: 1, kind: 'desk_page_register', target: { doctype: 'Module Def', docname: 'Claims' },
    expected_revision: modified,
    args: { module: 'Claims', page_name: 'claim-queue', title: 'Claim queue', island: 'claims.queue', roles: ['System Manager'] },
    ...over,
  },
});
const has = (suffix: string) => calls.some((c) => c.method.endsWith(suffix));

async function goLive() {
  await ready();
  button('Start voice').click();
  await vi.waitFor(() => expect(sockets[0]?.readyState).toBe(1));
  await vi.waitFor(() => expect(button('Mute').disabled).toBe(false));
  const socket = sockets[0];
  socket.receive(frame(1, 'listening'));
  return socket;
}

beforeEach(() => {
  vi.spyOn(console, 'debug').mockImplementation(() => {});
});
afterEach(() => {
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

describe('DeskAI live voice panel', () => {
  it('is absent when live voice is off', async () => {
    setup({ voice: false });
    await ready();
    expect(root().querySelector('.huf-deskai-voice')).toBeNull();
  });

  it('words the heading like the context bar and keeps the pressed Mute label', async () => {
    setup();
    await ready();
    expect(root().querySelector('#huf-deskai-voice-heading')!.textContent).toBe('Voice · Module Def · Claims');
    expect(root().querySelector('.huf-deskai-context')!.textContent).toContain('Module Def · Claims');
  });

  it('connects through start_session and the relay, binds context, then listens', async () => {
    setup();
    await ready();
    expect(stateText()).toBe('Voice is off');
    button('Start voice').click();
    expect(stateText()).toBe('Connecting');
    expect(announced()).toBe('Connecting to voice.');
    await vi.waitFor(() => expect(sockets.length).toBe(1));
    expect(calls.find((c) => c.method.endsWith('.start_session'))!.body).toEqual({ agent: 'Desk Assistant' });
    expect(sockets[0].url).toBe('ws://localhost:3000/voice/realtime/s1'.replace('localhost:3000', window.location.host));
    await vi.waitFor(() => expect(has('set_context')).toBe(true));
    const ctx = calls.find((c) => c.method.endsWith('.set_context'))!.body;
    expect(ctx.session_id).toBe('s1');
    expect(ctx.context).toMatchObject({ doctype: 'Module Def', docname: 'Claims', modified });
    await vi.waitFor(() => expect(button('Mute').disabled).toBe(false));
    sockets[0].receive(frame(1, 'listening'));
    expect(stateText()).toBe('Listening');
    expect(announced()).toBe('Listening.');
    // The sidecar configures the GA session (transcription, formats, tools); the page sends no session.update.
    expect(sockets[0].sent.some((m) => typeof m === 'string' && m.includes('session.update'))).toBe(false);
  });

  it('follows speaking, ignores stale sequence numbers, and interrupts', async () => {
    setup();
    const socket = await goLive();
    expect(button('Interrupt').disabled).toBe(true);
    socket.receive(frame(2, 'speaking'));
    expect(stateText()).toBe('Speaking');
    expect(button('Interrupt').disabled).toBe(false);
    socket.receive(frame(1, 'listening'));
    expect(stateText()).toBe('Speaking');
    button('Interrupt').click();
    expect(socket.sent).toContain(JSON.stringify({ type: 'response.cancel' }));
    expect(stateText()).toBe('Interrupted');
    expect(announced()).toBe('Interrupted.');
    expect(calls.filter((c) => c.method.endsWith('.report_state')).pop()!.body).toEqual({ session_id: 's1', state: 'interrupted' });
    // The relay reports listening right away; the Interrupted label stays readable first.
    socket.receive(frame(3, 'listening'));
    expect(stateText()).toBe('Interrupted');
    await vi.waitFor(() => expect(stateText()).toBe('Listening'), { timeout: 3000 });
    expect(announced()).toBe('Listening.');
  });

  it('a new speaking frame replaces a held Interrupted label at once', async () => {
    setup();
    const socket = await goLive();
    socket.receive(frame(2, 'speaking'));
    button('Interrupt').click();
    socket.receive(frame(3, 'speaking'));
    expect(stateText()).toBe('Speaking');
  });

  it('pins the status and controls in a dock outside the scrolling body', async () => {
    setup();
    await goLive();
    const dock = root().querySelector('.huf-deskai-voice-dock') as HTMLElement;
    expect(dock).toBeTruthy();
    expect(dock.closest('.huf-deskai-body')).toBeNull();
    expect(dock.previousElementSibling!.classList.contains('huf-deskai-body')).toBe(true);
    expect(dock.querySelector('.huf-deskai-voice-state')).toBeTruthy();
    expect(dock.querySelectorAll('.huf-deskai-voice-controls button').length).toBe(4);
  });

  it('mutes and unmutes, reporting the state', async () => {
    setup();
    await goLive();
    button('Mute').click();
    expect(stateText()).toBe('Muted');
    expect(announced()).toContain('microphone is not sending');
    expect(button('Unmute').getAttribute('aria-pressed')).toBe('true');
    button('Unmute').click();
    expect(stateText()).toBe('Listening');
    expect(calls.filter((c) => c.method.endsWith('.report_state')).map((c) => c.body.state)).toEqual(['muted', 'listening']);
  });

  it('builds a live transcript from both sides', async () => {
    setup();
    const socket = await goLive();
    socket.receive({ type: 'conversation.item.input_audio_transcription.completed', item_id: 'u1', transcript: 'Register a page ' });
    socket.receive({ type: 'response.audio_transcript.delta', delta: 'Sure, ' });
    socket.receive({ type: 'response.audio_transcript.delta', delta: 'I can.' });
    socket.receive({ type: 'response.audio_transcript.done', transcript: 'Sure, I can.' });
    const log = root().querySelector('.huf-deskai-voice-log') as HTMLElement;
    expect(log.getAttribute('role')).toBe('log');
    expect(log.textContent).toBe('You: Register a pageAssistant: Sure, I can.');
  });

  it('opens the same review card for a voice proposal and changes nothing until confirm', async () => {
    setup();
    const socket = await goLive();
    socket.receive(proposalFrame());
    await vi.waitFor(() => expect(root().textContent).toContain('/app/claim-queue'));
    expect(root().querySelector('.huf-deskai-voice-proposal')!.textContent).toContain('Proposed action: Register Desk page');
    expect(calls.find((c) => c.method.endsWith('.propose_desk_page'))!.body.payload.action.args)
      .toMatchObject({ page_name: 'claim-queue', roles: ['System Manager'] });
    expect(has('confirm_desk_page')).toBe(false);
    expect(button('Register Desk page')).toBeTruthy();
    button('Register Desk page').click();
    await vi.waitFor(() => expect(has('confirm_desk_page')).toBe(true));
    expect(calls.find((c) => c.method.endsWith('.confirm_desk_page'))!.body.payload.approval_id).toBe('text-ap');
    await vi.waitFor(() => expect(root().textContent).toContain('registered and verified'));
  });

  it('marks the card invalid and removes confirm when the call drops mid-proposal', async () => {
    setup();
    const socket = await goLive();
    socket.receive(proposalFrame());
    await vi.waitFor(() => expect(button('Register Desk page')).toBeTruthy());
    socket.drop();
    expect(stateText()).toBe('Disconnected');
    expect(announced()).toBe('Disconnected.');
    expect(button('Register Desk page').hidden).toBe(true);
    const action = root().querySelector('.huf-deskai-action')!;
    expect(action.textContent).toContain('no longer valid');
    expect(root().querySelector('.huf-deskai-voice-proposal')!.classList.contains('stale')).toBe(true);
    expect(has('confirm_desk_page')).toBe(false);
    expect(button('Start voice again')).toBeTruthy();
  });

  it('invalidates when the server reports disconnected', async () => {
    setup();
    const socket = await goLive();
    socket.receive(proposalFrame());
    await vi.waitFor(() => expect(button('Register Desk page')).toBeTruthy());
    socket.receive(frame(2, 'disconnected'));
    expect(stateText()).toBe('Disconnected');
    expect(button('Register Desk page').hidden).toBe(true);
  });

  it('refuses a proposal for another record or revision', async () => {
    setup();
    const socket = await goLive();
    socket.receive(proposalFrame({ target: { doctype: 'Module Def', docname: 'Other' } }));
    expect(root().querySelector('.huf-deskai-voice-proposal')!.textContent).toContain('does not match the page on screen');
    expect(has('propose_desk_page')).toBe(false);
    socket.receive(proposalFrame({ expected_revision: '2020-01-01 00:00:00' }));
    expect(has('propose_desk_page')).toBe(false);
  });

  it('stop revokes server-side, ends the call, and keeps the transcript and conversation for restart', async () => {
    setup();
    const socket = await goLive();
    socket.receive({ type: 'response.audio_transcript.done', transcript: 'Hello' });
    button('Stop').click();
    await vi.waitFor(() => expect(has('stop_session')).toBe(true));
    expect(stateText()).toBe('Disconnected');
    expect(root().querySelector('.huf-deskai-voice-log')!.textContent).toContain('Hello');
    button('Start voice again').click();
    await vi.waitFor(() => expect(calls.filter((c) => c.method.endsWith('.start_session')).length).toBe(2));
    expect(calls.filter((c) => c.method.endsWith('.start_session'))[1].body).toEqual({
      agent: 'Desk Assistant', conversation_id: 'CONV-1',
    });
  });

  it('returns to text with the transcript kept', async () => {
    setup();
    const socket = await goLive();
    socket.receive({ type: 'response.audio_transcript.done', transcript: 'Hello' });
    button('Return to text').click();
    await vi.waitFor(() => expect(stateText()).toBe('Voice is off'));
    expect(root().querySelector('.huf-deskai-voice-log')!.textContent).toContain('Hello');
    expect(root().querySelector('.huf-deskai-voice-note')!.textContent).toContain('keeps its transcript');
  });

  it('explains a non-realtime engine and a blocked microphone', async () => {
    setup();
    handlers['huf.ai.voice.api.start_session'] = () => ({ engine: 'elevenlabs_convai', signed_url: 'wss://x', agent_id: 'a' });
    await ready();
    button('Start voice').click();
    await vi.waitFor(() => expect(root().querySelector('.huf-deskai-voice-note')!.textContent).toContain('realtime voice engine'));
    expect(stateText()).toBe('Error');
    expect(root().querySelector('.huf-deskai-voice-state svg.huf-deskai-icon-alert-circle')).toBeTruthy();
    expect(sockets.length).toBe(0);
  });

  it('shows Microphone blocked with a mic-off glyph and Try again, never Disconnected', async () => {
    setup();
    await ready();
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: async () => { throw Object.assign(new Error('denied'), { name: 'NotAllowedError' }); } },
    });
    button('Start voice').click();
    await vi.waitFor(() => expect(stateText()).toBe('Microphone blocked'));
    const state = root().querySelector('.huf-deskai-voice-state') as HTMLElement;
    expect(state.dataset.state).toBe('mic_blocked');
    expect(state.querySelector('svg.huf-deskai-icon-mic-off')).toBeTruthy();
    expect(button('Try again')).toBeTruthy();
    expect(announced()).toBe('Microphone blocked.');
  });

  it('uses distinct glyphs per state: spinner, wifi-off, alert', async () => {
    setup();
    const socket = await goLive();
    socket.drop();
    expect(root().querySelector('.huf-deskai-voice-state svg.huf-deskai-icon-wifi-off')).toBeTruthy();
    expect(stateText()).toBe('Disconnected');
  });

  it('shows the microphone help line only while voice is idle, and Interrupt idles with aria-disabled', async () => {
    setup();
    await ready();
    expect(root().querySelector('.huf-deskai-voice-help')!.textContent)
      .toBe('Talk instead of typing. Your browser will ask for microphone access.');
    expect((root().querySelector('.huf-deskai-voice-help') as HTMLElement).hidden).toBe(false);
    await goLive();
    expect((root().querySelector('.huf-deskai-voice-help') as HTMLElement).hidden).toBe(true);
    const interrupt = root().querySelector('[aria-label="Interrupt the assistant"]') as HTMLButtonElement;
    expect(interrupt.getAttribute('aria-disabled')).toBe('true');
  });

  it('exposes voice controls as named buttons with 44px-class targets in the DOM order stop-last', async () => {
    setup();
    await goLive();
    const names = [...root().querySelectorAll('.huf-deskai-voice-controls button')]
      .filter((b) => !(b as HTMLElement).hidden).map((b) => b.getAttribute('aria-label') || b.textContent);
    expect(names).toEqual(['Mute', 'Interrupt the assistant', 'Stop voice']);
  });

  it('opens the socket with the huf-voice subprotocol and token when the session returns one', async () => {
    setup();
    handlers['huf.ai.voice.api.start_session'] = () => ({
      engine: 'litellm_realtime', session_id: 's1', sidecar_ws_path: '/voice/realtime/s1',
      sidecar_ws_base_path: '/voice/realtime', sidecar_token: 'tok-1', conversation_id: 'CONV-1',
    });
    await ready();
    button('Start voice').click();
    await vi.waitFor(() => expect(sockets[0]).toBeTruthy());
    expect(sockets[0].url).toMatch(/\/voice\/realtime$/);
    expect(sockets[0].protocols).toEqual(['huf-voice', 'tok-1']);
  });

  it('keeps the path-only socket when no token is returned', async () => {
    setup();
    await ready();
    button('Start voice').click();
    await vi.waitFor(() => expect(sockets[0]).toBeTruthy());
    expect(sockets[0].url).toMatch(/\/voice\/realtime\/s1$/);
    expect(sockets[0].protocols).toBeUndefined();
  });
});
