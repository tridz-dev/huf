// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { postToHost } from '../bridge';
import { initEmbedTheme } from '../theme';
import { EMBED_CONTRACT } from '../contract';

const A = 'https://a.example';
const B = 'https://b.example';

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState({}, '', '/');
});

it('sends guest.ready to each allowed origin, then only to the host.init origin', () => {
  const postMessage = vi.fn();
  const parent = { postMessage } as unknown as Window;
  vi.spyOn(window, 'parent', 'get').mockReturnValue(parent);
  (window as unknown as { frappe: unknown }).frappe = { boot: { huf_embed: { allowed_origins: [A, B] } } };
  // Matched like the server does: any case, repeated slashes.
  window.history.replaceState({}, '', `${window.location.origin}//HUF//Embed/flow/f1`);

  const stop = initEmbedTheme();
  expect(postMessage.mock.calls.map(([m, o]) => [m.type, o])).toEqual([['guest.ready', A], ['guest.ready', B]]);
  expect(postMessage.mock.calls[0][0].payload).toEqual({ contract: EMBED_CONTRACT });

  const event = new MessageEvent('message', { data: { ns: 'huf.flow.embed', v: 1, type: 'host.init', payload: {} }, origin: B });
  Object.defineProperty(event, 'source', { value: parent });
  window.dispatchEvent(event);
  postMessage.mockClear();
  postToHost('guest.dirty', { flow_id: 'f1', dirty: true });
  expect(postMessage.mock.calls.map(([, o]) => o)).toEqual([B]);
  stop();
});

it('trusts one origin set: host UI messages from the https-upgraded parent are accepted like theme messages', async () => {
  const { initEmbedHostUi, hostHandles, resetHostUi } = await import('../hostUi');
  const parent = { postMessage: vi.fn() } as unknown as Window;
  vi.spyOn(window, 'parent', 'get').mockReturnValue(parent);
  Object.defineProperty(window.location, 'ancestorOrigins', { value: ['https://a.example'], configurable: true });
  (window as unknown as { frappe: unknown }).frappe = { boot: { huf_embed: { allowed_origins: ['http://a.example'] } } };
  const stop = initEmbedHostUi();
  const send = (origin: string) => {
    const event = new MessageEvent('message', { data: { ns: 'huf.flow.embed', v: 1, type: 'host.init', payload: { host_ui: ['toast'] } }, origin });
    Object.defineProperty(event, 'source', { value: parent });
    window.dispatchEvent(event);
  };
  send('https://other.example');
  expect(hostHandles('toast')).toBe(false);
  send('https://a.example');
  expect(hostHandles('toast')).toBe(true);
  stop();
  resetHostUi();
});
