// @vitest-environment jsdom
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { methodUrl } from '@/lib/api';

const js = import.meta.glob('../../../huf/public/js/deskai/steer_client.js', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const hooks = readFileSync(resolve(process.cwd(), '../huf/hooks.py'), 'utf8');
const api = () => (window as any).hufDeskaiSteer;

beforeAll(() => { (0, eval)(Object.values(js)[0]); });

function ok(message: unknown) { return Promise.resolve({ ok: true, json: () => Promise.resolve({ message }) }); }
function fail(text: string) {
  return Promise.resolve({ ok: false, json: () => Promise.resolve({ _server_messages: JSON.stringify([JSON.stringify({ message: text })]) }) });
}

beforeEach(() => { api().reset(); vi.restoreAllMocks(); });

describe('hufDeskaiSteer guidance chips', () => {
  it('is registered through _versioned in hooks.py', () => {
    expect(hooks).toContain('_versioned("/assets/huf/js/deskai/steer_client.js")');
  });

  it('queues a chip, then marks it applied when guidance_applied arrives', async () => {
    const fetchMock = vi.fn(() => ok({ queued: true, pending: 1 }));
    vi.stubGlobal('fetch', fetchMock);
    await api().sendGuidance('RUN1', ' use the sales module ');
    expect(api().getChips()).toMatchObject([{ text: 'use the sales module', state: 'queued', runId: 'RUN1' }]);
    const [url, init] = (fetchMock.mock.calls[0] as unknown) as [string, any];
    expect(url).toBe(methodUrl('huf.ai.deskai.steer.send_guidance'));
    expect(JSON.parse(init.body)).toEqual({ run_id: 'RUN1', text: 'use the sales module' });
    expect(api().handleEvent({ type: 'guidance_applied', agent_run_id: 'RUN1', count: 1 })).toBe(true);
    expect(api().getChips()[0].state).toBe('applied');
  });

  it('without realtime, polls how much guidance is still queued and marks the rest applied', async () => {
    vi.stubGlobal('fetch', vi.fn(() => ok({ queued: true })));
    await api().sendGuidance('RUN1', 'one');
    await api().sendGuidance('RUN1', 'two');
    const fetchMock = vi.fn(() => ok({ pending: 1 }));
    vi.stubGlobal('fetch', fetchMock);
    expect(await api().pollApplied('RUN1')).toBe(1);
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toBe(methodUrl('huf.ai.deskai.steer.guidance_status'));
    expect(api().getChips().map((c: any) => c.state)).toEqual(['applied', 'queued']);
  });

  it('applies chips oldest first and only for the matching run', async () => {
    vi.stubGlobal('fetch', vi.fn(() => ok({ queued: true })));
    await api().sendGuidance('RUN1', 'one');
    await api().sendGuidance('RUN1', 'two');
    await api().sendGuidance('RUN2', 'other');
    api().handleEvent({ type: 'guidance_applied', agent_run_id: 'RUN1', count: 1 });
    expect(api().getChips().map((c: any) => c.state)).toEqual(['applied', 'queued', 'queued']);
    api().handleEvent({ type: 'guidance_applied', agent_run_id: 'RUN1', count: 5 });
    expect(api().getChips().map((c: any) => c.state)).toEqual(['applied', 'applied', 'queued']);
    expect(api().pending('RUN2')).toHaveLength(1);
  });

  it('marks a chip failed when the server refuses, and when the run ends first', async () => {
    vi.stubGlobal('fetch', vi.fn(() => fail('Run not found or access denied')));
    await expect(api().sendGuidance('RUN1', 'x')).rejects.toThrow('Run not found');
    expect(api().getChips()[0]).toMatchObject({ state: 'failed', error: 'Run not found or access denied' });
    vi.stubGlobal('fetch', vi.fn(() => ok({ queued: true })));
    await api().sendGuidance('RUN3', 'late');
    api().runEnded('RUN3');
    expect(api().getChips()[1].state).toBe('failed');
  });

  it('rejects empty guidance without calling the server', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    await expect(api().sendGuidance('RUN1', '   ')).rejects.toThrow();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(api().handleEvent({ type: 'tool_call_started' })).toBe(false);
  });
});

describe('hufDeskaiSteer plan state', () => {
  it('tracks plan_proposed, approve and edit', async () => {
    api().handleEvent({ type: 'plan_proposed', plan: '1. Do it', status: 'proposed', plan_first: true, approved: false, revision: 1 });
    expect(api().getPlan()).toMatchObject({ status: 'proposed', plan: '1. Do it', approved: false });
    const fetchMock = vi.fn()
      .mockReturnValueOnce(ok({ status: 'proposed', plan: '1. Edited', plan_first: true, approved: false, revision: 2 }))
      .mockReturnValueOnce(ok({ status: 'approved', plan: '1. Edited', plan_first: true, approved: true, revision: 2 }));
    vi.stubGlobal('fetch', fetchMock);
    await api().editPlan('CONV', '1. Edited');
    expect(api().getPlan().plan).toBe('1. Edited');
    expect(api().getPlan().approved).toBe(false);
    await api().approvePlan('CONV');
    expect(api().getPlan()).toMatchObject({ status: 'approved', approved: true });
    expect((fetchMock.mock.calls[1] as any)[0]).toBe(methodUrl('huf.ai.deskai.modes.plan_gate.approve_plan'));
  });
});
