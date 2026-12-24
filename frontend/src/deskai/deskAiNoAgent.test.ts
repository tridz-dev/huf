// @vitest-environment jsdom
/* eslint-disable @typescript-eslint/no-explicit-any -- loose doubles for an untyped Desk script */
import { afterEach, describe, expect, it, vi } from 'vitest';

const sources = import.meta.glob('../../../huf/public/js/huf_deskai.bundle.js', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;
const bundle = Object.values(sources)[0];

let changeHandlers: Array<() => void> = [];

function setup(agentFor: (route: string) => string | null, route: string[], roles: string[] = []) {
  let current = route;
  changeHandlers = [];
  Object.assign(window, {
    cur_frm: undefined,
    frappe: {
      boot: { site_name: 'site.test' },
      session: { user: 'u@example.com' },
      user: { has_role: (role: string) => roles.includes(role) },
      csrf_token: 'tok',
      get_route: () => current,
      set_route: (...parts: string[]) => { current = parts; changeHandlers.forEach((fn) => fn()); },
      router: { on: (_event: string, fn: () => void) => changeHandlers.push(fn) },
    },
  });
  vi.stubGlobal('fetch', async (url: string, init: { body: string }) => {
    const method = new URL(String(url), 'http://x').pathname.split('/').pop() as string;
    const body = JSON.parse(init.body);
    if (method !== 'huf.ai.deskai.runtime_api.bootstrap') return { ok: true, json: async () => ({ message: [] }) };
    return { ok: true, json: async () => ({ message: {
      settings: { version: 1, enabled: true, default_agent: agentFor(body.context.route), allowed_actions: [],
        launcher_position: 'Bottom Right', launcher_style: 'Icon Only', voice_enabled: false },
      context: body.context,
    } }) };
  });
  document.body.replaceChildren();
  new Function(bundle)();
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));
const status = () => document.querySelector('.huf-deskai-status');

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.replaceChildren();
});

describe('DeskAI on a page without an assistant', () => {
  it('says no assistant is set up instead of promising messaging later', async () => {
    setup(() => null, ['journey-builder', 'JRN-1']);
    await flush(); await flush();
    expect(status()?.textContent).toBe('No assistant is set up for this page.');
    expect(document.body.textContent).not.toContain('Messaging is not available yet');
    expect((document.querySelector('.huf-deskai-composer textarea') as HTMLTextAreaElement).disabled).toBe(true);
    expect(document.querySelector('.huf-deskai-status-link')).toBeNull();
  });

  it('links a System Manager to the DeskAI settings', async () => {
    setup(() => null, [''], ['System Manager']);
    await flush(); await flush();
    const link = document.querySelector('.huf-deskai-status-link') as HTMLAnchorElement;
    expect(link.getAttribute('href')).toBe('/app/huf-deskai-settings');
  });

  it('re-bootstraps on an SPA route change and opens the chat once the new page has an assistant', async () => {
    setup((route) => (route.startsWith('journey') ? 'Happiol Assistant' : null), ['']);
    await flush(); await flush();
    expect(status()?.textContent).toBe('No assistant is set up for this page.');
    (window as any).frappe.set_route('journeys');
    await flush(); await flush(); await flush();
    expect(status()).toBeNull();
    expect(document.querySelector('.huf-deskai-composer textarea')).not.toBeNull();
    expect(document.querySelectorAll('#huf-deskai-root').length).toBe(1);
  });
});
