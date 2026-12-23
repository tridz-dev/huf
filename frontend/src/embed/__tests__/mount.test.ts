// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import '../huf-flow-builder';
import { contractSatisfies, EMBED_CONTRACT, parseContract } from '../contract';

const ORIGIN = 'https://huf.example';
const msg = (type: string, payload: object, extra: object = {}) => ({ ns: 'huf.flow.embed', v: 1, type, payload, ...extra });

describe('<huf-flow-builder>', () => {
  let element: HTMLElement;
  let events: Array<[string, unknown]>;

  const frame = () => element.querySelector('iframe')!;
  const send = (data: unknown, origin = ORIGIN, source: unknown = frame().contentWindow) => {
    const event = new MessageEvent('message', { data, origin });
    Object.defineProperty(event, 'source', { value: source });
    window.dispatchEvent(event);
  };

  beforeEach(() => {
    vi.useFakeTimers();
    events = [];
    element = document.createElement('huf-flow-builder');
    for (const name of ['ready', 'saved', 'error']) {
      element.addEventListener(name, (e) => events.push([name, (e as CustomEvent).detail]));
    }
    element.setAttribute('flow', 'a b');
    element.setAttribute('app', 'happiol');
    element.setAttribute('src-origin', ORIGIN);
    element.setAttribute('theme', '{"accent":"#2563eb"}');
    document.body.append(element);
  });
  afterEach(() => {
    element.remove();
    vi.useRealTimers();
  });

  it('frames the embed route with the app scope and theme', () => {
    const url = new URL(frame().src);
    expect(url.origin + url.pathname).toBe(`${ORIGIN}/huf/embed/flow/a%20b`);
    expect(url.searchParams.get('app')).toBe('happiol');
    expect(JSON.parse(atob(url.searchParams.get('theme')!))).toEqual({ accent: '#2563eb' });
  });

  it('answers guest.ready and later theme changes at the frame origin only', () => {
    const post = vi.spyOn(frame().contentWindow!, 'postMessage').mockImplementation(() => {});
    send(msg('guest.ready', { contract: '1.1' }));
    element.setAttribute('mode', 'dark');
    expect(post.mock.calls).toEqual([
      [msg('host.init', { mode: undefined, tokens: { accent: '#2563eb' } }), ORIGIN],
      [msg('host.theme', { mode: 'dark', tokens: { accent: '#2563eb' } }), ORIGIN],
    ]);
  });

  it('reports the frame contract in ready; a frame without one is 1.0', () => {
    send(msg('guest.ready', { contract: '1.1' }));
    send(msg('guest.ready', {}));
    expect(events).toEqual([['ready', { contract: '1.1' }], ['ready', { contract: '1.0' }]]);
  });

  it('refuses a frame that does not satisfy the host contract, without Retry', () => {
    element.setAttribute('contract', '1.1');
    const post = vi.spyOn(frame().contentWindow!, 'postMessage').mockImplementation(() => {});
    send(msg('guest.ready', {}));
    expect(post).not.toHaveBeenCalled();
    expect(element.querySelector('iframe')).toBeNull();
    expect(element.querySelector('[role=alert]')!.textContent).toContain('does not match');
    expect(element.querySelector('button')).toBeNull();
    expect(events).toEqual([['error', { code: 'contract_mismatch' }]]);
  });

  it('accepts a newer minor of the same major', () => {
    element.setAttribute('contract', '1.0');
    send(msg('guest.ready', { contract: '1.1' }));
    expect(events).toEqual([['ready', { contract: '1.1' }]]);
  });

  it('exposes its contract on the element class', () => {
    expect((customElements.get('huf-flow-builder') as unknown as { contract: string }).contract).toBe(EMBED_CONTRACT);
  });

  it('ignores foreign, malformed and oversize messages', () => {
    const saved = { flow_id: 'a', version: 2, unfinished: 0 };
    send(msg('guest.saved', saved), 'https://evil.example');
    send(msg('guest.saved', saved), ORIGIN, window);
    send(msg('guest.saved', saved, { ns: 'x' }));
    send(msg('guest.saved', saved, { v: 2 }));
    send(msg('guest.saved', { ...saved, pad: 'x'.repeat(9000) }));
    send(msg('guest.saved', { ...saved, version: '2' }));
    send(msg('toString', {}));
    expect(events).toEqual([]);
    send(msg('guest.saved', { ...saved, flow_name: 'secret' }));
    expect(events).toEqual([['saved', saved]]);
  });

  it('reloads for another flow', () => {
    const first = frame();
    element.setAttribute('flow', 'other');
    expect(frame()).not.toBe(first);
    expect(element.querySelectorAll('iframe')).toHaveLength(1);
  });

  it('shows its own failure state without guest.ready, with Retry', () => {
    vi.advanceTimersByTime(20_000);
    expect(element.querySelector('iframe')).toBeNull();
    expect(events).toEqual([['error', { code: 'load_failed' }]]);
    element.querySelector('button')!.click();
    expect(frame()).toBeTruthy();
  });
});

describe('<huf-flow-builder> host UI handshake (contract 1.2)', () => {
  let element: HTMLElement;
  const frame = () => element.querySelector('iframe')!;
  const fromFrame = (data: unknown, origin = ORIGIN) => {
    const event = new MessageEvent('message', { data, origin });
    Object.defineProperty(event, 'source', { value: frame().contentWindow });
    window.dispatchEvent(event);
  };

  beforeEach(() => {
    vi.useFakeTimers();
    element = document.createElement('huf-flow-builder');
    element.setAttribute('flow', 'f1');
    element.setAttribute('app', 'happiol');
    element.setAttribute('src-origin', ORIGIN);
    element.setAttribute('host-ui', 'toast confirm step_panel');
    document.body.append(element);
  });
  afterEach(() => { element.remove(); vi.useRealTimers(); });

  it('offers its host_ui features in host.init, then relays step, toast and confirm events', () => {
    const post = vi.spyOn(frame().contentWindow!, 'postMessage').mockImplementation(() => {});
    const seen: Array<[string, unknown]> = [];
    for (const name of ['step-selected', 'toast', 'confirm']) element.addEventListener(name, (e) => seen.push([name, (e as CustomEvent).detail]));
    fromFrame(msg('guest.ready', { contract: EMBED_CONTRACT }));
    expect(post.mock.calls[0][0]).toMatchObject({ type: 'host.init', payload: { host_ui: ['toast', 'confirm', 'step_panel'] } });
    expect((post.mock.calls[0] as unknown[])[1]).toBe(ORIGIN);
    fromFrame(msg('guest.step_selected', { node_id: 'n1', type: 'send.message', config: { template: 't' }, can_edit: true }));
    fromFrame(msg('guest.toast', { kind: 'error', title: 'Could not save' }));
    fromFrame(msg('guest.confirm', { request_id: 'c1', kind: 'delete_step' }));
    expect(seen.map(([n]) => n)).toEqual(['step-selected', 'toast', 'confirm']);
    expect(seen[1][1]).toEqual({ kind: 'error', title: 'Could not save' });
  });

  it('sends step_panel claims, patches and confirm answers to the frame origin only', () => {
    const post = vi.spyOn(frame().contentWindow!, 'postMessage').mockImplementation(() => {});
    fromFrame(msg('guest.ready', {}));
    post.mockClear();
    const handle = element as unknown as {
      stepPanel(id: string | null, owned: boolean): void;
      stepPatch(id: string, c: Record<string, string>): void;
      confirmResult(id: string, ok: boolean): void;
    };
    handle.stepPanel('n1', true);
    handle.stepPatch('n1', { template: 'promo' });
    handle.confirmResult('c1', true);
    expect(post.mock.calls.map(([m]) => m.type)).toEqual(['host.step_panel', 'host.step_patch', 'host.confirm_result']);
    expect(post.mock.calls.every((c) => (c as unknown[])[1] === ORIGIN)).toBe(true);
  });

  it('drops guest 1.2 messages from another origin or with an oversize or malformed payload', () => {
    const seen: string[] = [];
    for (const name of ['step-selected', 'toast', 'confirm']) element.addEventListener(name, () => seen.push(name));
    fromFrame(msg('guest.toast', { kind: 'error', title: 'x' }), 'https://evil.example');
    fromFrame(msg('guest.toast', { kind: 'error', title: 'x'.repeat(301) }));
    fromFrame(msg('guest.step_selected', { node_id: 'n1', config: { a: { nested: 1 } } }));
    expect(seen).toEqual([]);
  });
});

describe('embed contract', () => {
  it('parses major.minor only', () => {
    expect(parseContract('1.1')).toEqual([1, 1]);
    expect(parseContract('1')).toBeNull();
    expect(parseContract('1.1.0')).toBeNull();
    expect(parseContract(2)).toBeNull();
  });
  it('needs the same major and a minor at least as new', () => {
    expect(contractSatisfies('1.1', '1.0')).toBe(true);
    expect(contractSatisfies('1.1', '1.1')).toBe(true);
    expect(contractSatisfies('1.0', '1.1')).toBe(false);
    expect(contractSatisfies('2.0', '1.1')).toBe(false);
    expect(contractSatisfies('x', '1.0')).toBe(false);
  });
});
