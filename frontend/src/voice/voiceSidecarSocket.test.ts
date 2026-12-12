import { afterEach, describe, expect, it, vi } from 'vitest';
import { openSidecarSocket } from './voiceSidecarSocket';

describe('openSidecarSocket', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('keeps the token out of the URL when the server supplies it separately', () => {
    const ws = vi.fn();
    vi.stubGlobal('WebSocket', ws);
    openSidecarSocket('wss:', 'h.test', {
      sidecar_ws_path: '/voice/realtime/s?token=T',
      sidecar_ws_base_path: '/voice/realtime/s',
      sidecar_token: 'T',
    });
    expect(ws).toHaveBeenCalledWith('wss://h.test/voice/realtime/s', ['huf-voice', 'T']);
  });

  it('falls back to the query form for older servers', () => {
    const ws = vi.fn();
    vi.stubGlobal('WebSocket', ws);
    openSidecarSocket('ws:', 'h.test', { sidecar_ws_path: '/voice/realtime/s?token=T' });
    expect(ws).toHaveBeenCalledWith('ws://h.test/voice/realtime/s?token=T');
  });

  it('asks for JSON audio frames when requested', () => {
    const ws = vi.fn();
    vi.stubGlobal('WebSocket', ws);
    openSidecarSocket(
      'wss:',
      'h.test',
      { sidecar_ws_path: '/voice/realtime/s?token=T', sidecar_ws_base_path: '/voice/realtime/s', sidecar_token: 'T' },
      true
    );
    expect(ws).toHaveBeenCalledWith('wss://h.test/voice/realtime/s?frames=json', ['huf-voice', 'T']);
    openSidecarSocket('ws:', 'h.test', { sidecar_ws_path: '/voice/realtime/s?token=T' }, true);
    expect(ws).toHaveBeenCalledWith('ws://h.test/voice/realtime/s?token=T&frames=json');
  });
});
