// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.fn();
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: (...a: unknown[]) => post(...a) } }));

import { useVoiceCall } from './useVoiceCall';

class FakeWS {
  static OPEN = 1;
  static instances: FakeWS[] = [];
  readyState = 1;
  sent: unknown[] = [];
  closed = false;
  onclose: unknown = null;
  onerror: unknown = null;
  onmessage: unknown = null;
  listeners: Record<string, Array<(e: unknown) => void>> = {};
  constructor(public url: string) {
    FakeWS.instances.push(this);
  }
  addEventListener(t: string, fn: (e: unknown) => void) {
    (this.listeners[t] ||= []).push(fn);
  }
  send(d: unknown) {
    this.sent.push(d);
  }
  close() {
    this.closed = true;
  }
  emit(t: string, e: unknown = {}) {
    (this.listeners[t] || []).forEach((fn) => fn(e));
  }
}

class FakeCtx {
  currentTime = 0;
  sampleRate = 24000;
  destination = {};
  close = vi.fn(() => Promise.resolve());
  createBuffer(_c: number, len: number, rate: number) {
    return { duration: len / rate, copyToChannel: vi.fn() };
  }
  createBufferSource() {
    return { connect: vi.fn(), start: vi.fn(), stop: vi.fn(), onended: null };
  }
  createMediaStreamSource() {
    return { connect: vi.fn(), disconnect: vi.fn() };
  }
  static processor: { onaudioprocess: ((e: unknown) => void) | null } | null = null;
  createScriptProcessor() {
    const p = { connect: vi.fn(), disconnect: vi.fn(), onaudioprocess: null };
    FakeCtx.processor = p;
    return p;
  }
  createGain() {
    return { gain: { value: 1 }, connect: vi.fn() };
  }
}

const REALTIME = { engine: 'litellm_realtime', session_id: 'sid1', sidecar_ws_path: '/voice/realtime/sid1' };
const track = { stop: vi.fn() };
let getUserMedia: ReturnType<typeof vi.fn>;

const lastWs = () => FakeWS.instances[FakeWS.instances.length - 1];
const frame = (o: object) => ({ data: JSON.stringify(o) });

async function goLive(hook: ReturnType<typeof renderHook<ReturnType<typeof useVoiceCall>, unknown>>) {
  await act(async () => {
    await hook.result.current.start();
  });
  await act(async () => {
    lastWs().emit('open');
  });
}

beforeEach(() => {
  FakeWS.instances = [];
  post.mockReset();
  post.mockResolvedValue({ message: REALTIME });
  track.stop.mockReset();
  getUserMedia = vi.fn().mockResolvedValue({ getTracks: () => [track] });
  vi.stubGlobal('WebSocket', FakeWS);
  vi.stubGlobal('AudioContext', FakeCtx);
  Object.defineProperty(window, 'AudioContext', { value: FakeCtx, configurable: true });
  Object.defineProperty(navigator, 'mediaDevices', { value: { getUserMedia }, configurable: true });
  vi.spyOn(console, 'warn').mockImplementation(() => undefined);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('useVoiceCall (litellm_realtime, fake WebSocket and AudioContext)', () => {
  it('opens the sidecar url on the page origin and goes live', async () => {
    const hook = renderHook(() => useVoiceCall('A', 'conv1'));
    await goLive(hook);
    expect(post).toHaveBeenCalledWith('huf.ai.voice.api.start_session', { agent: 'A', conversation_id: 'conv1' });
    expect(lastWs().url).toBe(`ws://${window.location.host}/voice/realtime/sid1?frames=json`);
    expect(hook.result.current.status).toBe('live');
    expect(getUserMedia).toHaveBeenCalled();
  });

  it('start_session failure surfaces an error and opens no socket', async () => {
    post.mockRejectedValueOnce(new Error('boom'));
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await act(async () => {
      await hook.result.current.start();
    });
    expect(hook.result.current.status).toBe('error');
    expect(hook.result.current.error).toBeTruthy();
    expect(FakeWS.instances).toHaveLength(0);
  });

  it('mic permission denied ends in error with the browser message', async () => {
    getUserMedia.mockRejectedValueOnce(new Error('Permission denied'));
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    await vi.waitFor(() => expect(hook.result.current.status).toBe('error'));
    expect(hook.result.current.error).toBe('Permission denied');
  });

  it('malformed and unknown string frames are ignored', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    act(() => {
      lastWs().emit('message', { data: '{not json' });
      lastWs().emit('message', frame({ type: 'session.created' }));
    });
    expect(hook.result.current.status).toBe('live');
    expect(hook.result.current.transcript).toEqual([]);
  });

  it('streams agent deltas into one turn, then finalises it', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    act(() => {
      lastWs().emit('message', frame({ type: 'response.output_audio_transcript.delta', item_id: 'i1', delta: 'Hel' }));
      lastWs().emit('message', frame({ type: 'response.output_audio_transcript.delta', item_id: 'i1', delta: 'lo' }));
    });
    expect(hook.result.current.transcript).toEqual([{ id: 'i1', role: 'agent', text: 'Hello', final: false }]);
    act(() => {
      lastWs().emit('message', frame({ type: 'response.output_audio_transcript.done', item_id: 'i1', transcript: 'Hello there' }));
    });
    expect(hook.result.current.transcript).toEqual([{ id: 'i1', role: 'agent', text: 'Hello there', final: true }]);
  });

  it('user slot is reserved at speech_started so it stays above the reply; blank transcript removes it', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    act(() => {
      lastWs().emit('message', frame({ type: 'input_audio_buffer.speech_started', item_id: 'u1' }));
      lastWs().emit('message', frame({ type: 'response.output_audio_transcript.delta', item_id: 'a1', delta: 'Hi' }));
      lastWs().emit('message', frame({ type: 'conversation.item.input_audio_transcription.completed', item_id: 'u1', transcript: ' hello ' }));
    });
    expect(hook.result.current.transcript.map((t) => [t.id, t.role, t.text])).toEqual([
      ['u1', 'user', 'hello'],
      ['a1', 'agent', 'Hi'],
    ]);
    act(() => {
      lastWs().emit('message', frame({ type: 'input_audio_buffer.speech_started', item_id: 'u2' }));
      lastWs().emit('message', frame({ type: 'conversation.item.input_audio_transcription.completed', item_id: 'u2', transcript: '  ' }));
    });
    expect(hook.result.current.transcript.some((t) => t.id === 'u2')).toBe(false);
  });

  it('barge-in sends conversation.item.truncate for the item being played', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    const pcm = btoa(String.fromCharCode(...new Uint8Array(4800))); // 100 ms @ 24k
    act(() => {
      lastWs().emit('message', frame({ type: 'response.output_audio.delta', item_id: 'o1', delta: pcm }));
      lastWs().emit('message', frame({ type: 'input_audio_buffer.speech_started', item_id: 'u1' }));
    });
    const truncate = lastWs().sent.map((s) => JSON.parse(String(s))).find((m) => m.type === 'conversation.item.truncate');
    expect(truncate).toMatchObject({ item_id: 'o1', content_index: 0 });
    expect(truncate.audio_end_ms).toBeGreaterThanOrEqual(0);
    expect(truncate.audio_end_ms).toBeLessThanOrEqual(100);
  });

  it('fatal provider error ends the call; non-fatal keeps it live', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    act(() => {
      lastWs().emit('message', frame({ type: 'error', error: { code: 'some_recoverable', message: 'meh' } }));
    });
    expect(hook.result.current.status).toBe('live');
    act(() => {
      lastWs().emit('message', frame({ type: 'error', error: { code: 'invalid_api_key', message: 'bad key' } }));
    });
    expect(hook.result.current.status).toBe('error');
    expect(hook.result.current.error).toBe('bad key');
    expect(lastWs().closed).toBe(true);
    expect(track.stop).toHaveBeenCalled();
  });

  it('unexpected socket close while live is an error; stop() releases the session and stays ended', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    act(() => lastWs().emit('close'));
    expect(hook.result.current.status).toBe('error');

    post.mockClear();
    const hook2 = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook2);
    await act(async () => {
      await hook2.result.current.stop();
    });
    expect(post).toHaveBeenCalledWith('huf.ai.voice.api.end_session', { agent: 'A', session_id: 'sid1' });
    expect(hook2.result.current.status).toBe('ended');
    expect(lastWs().closed).toBe(true);
  });

  it('start() while already live is a no-op', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    await act(async () => {
      await hook.result.current.start();
    });
    expect(FakeWS.instances).toHaveLength(1);
  });

  it('muted mic sends no audio; unmuted sends raw binary PCM16', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    await vi.waitFor(() => expect(FakeCtx.processor?.onaudioprocess).toBeTruthy());
    const mic = { inputBuffer: { getChannelData: () => new Float32Array(4800).fill(0.5) } };
    act(() => FakeCtx.processor!.onaudioprocess!(mic));
    expect(lastWs().sent).toHaveLength(1);
    expect(lastWs().sent[0]).toBeInstanceOf(ArrayBuffer);
    expect((lastWs().sent[0] as ArrayBuffer).byteLength).toBe(4800 * 2);
    act(() => hook.result.current.mute());
    expect(hook.result.current.isMuted).toBe(true);
    act(() => FakeCtx.processor!.onaudioprocess!(mic));
    expect(lastWs().sent).toHaveLength(1);
    act(() => hook.result.current.unmute());
    act(() => FakeCtx.processor!.onaudioprocess!(mic));
    expect(lastWs().sent).toHaveLength(2);
  });

  it('unmount closes the socket and stops mic tracks', async () => {
    const hook = renderHook(() => useVoiceCall('A', undefined));
    await goLive(hook);
    await vi.waitFor(() => expect(getUserMedia).toHaveBeenCalled());
    await act(async () => {});
    hook.unmount();
    expect(lastWs().closed).toBe(true);
    expect(track.stop).toHaveBeenCalled();
  });
});
