// @vitest-environment jsdom
import { beforeAll, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const js = import.meta.glob('../../../huf/public/js/deskai/activity.js', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;
const hooks = readFileSync(resolve(process.cwd(), '../huf/hooks.py'), 'utf8');
const A = () => (window as any).hufDeskaiActivity;
beforeAll(() => { (0, eval)(Object.values(js)[0]); });

function clockTracker(opts: any = {}) {
  const c = { t: 1000 };
  const tracker = A().createTracker({ now: () => c.t, ...opts });
  return { c, tracker };
}
const started = (id: string, tool: string, args?: any) => ({ type: 'tool_call_started', tool_call_id: id, tool_name: tool, tool_args: args });
const done = (id: string, tool: string) => ({ type: 'tool_call_completed', tool_call_id: id, tool_name: tool, tool_result: { ok: 1 } });
const failed = (id: string, tool: string) => ({ type: 'tool_call_failed', tool_call_id: id, tool_name: tool, error: 'boom' });

describe('phase reducer', () => {
  it('starts in understanding', () => {
    expect(A().initialPhase(5)).toMatchObject({ phase: 'understanding', startedAt: 5 });
  });
  it('labels a create tool with its target', () => {
    const s = A().reducePhase(A().initialPhase(0), started('1', 'create_doctype', { name: 'Student' }), 10);
    expect(s).toMatchObject({ phase: 'running_tool', label: 'Creating DocType Student…', toolName: 'create_doctype', startedAt: 10 });
  });
  it('detects api tools, planning after completion, writing on message, done on success', () => {
    let s = A().reducePhase(A().initialPhase(0), started('1', 'http_request'), 1);
    expect(s.phase).toBe('calling_api');
    s = A().reducePhase(s, done('1', 'http_request'), 2);
    expect(s.phase).toBe('planning');
    s = A().reducePhase(s, { type: 'new_agent_message', kind: 'Agent', content: 'hi' }, 3);
    expect(s.phase).toBe('writing');
    s = A().reducePhase(s, { type: 'agent_run_status', status: 'Success' }, 4);
    expect(s.done).toBe(true);
    expect(A().reducePhase(s, started('2', 'x'), 5)).toBe(s);
  });
  it('ignores unknown events and does not mutate', () => {
    const s = A().initialPhase(0);
    expect(A().reducePhase(s, { type: 'nope' }, 1)).toBe(s);
  });
});

describe('grouping', () => {
  const mk = (names: string[], statuses: string[] = []) => names.map((n, i) => ({ id: 'c' + i, name: n, status: statuses[i] || 'done', startedAt: 0, endedAt: 10 }));
  it('groups consecutive same-name calls only', () => {
    const g = A().groupCalls(mk(['a', 'a', 'b', 'a']));
    expect(g.map((x: any) => [x.name, x.calls.length])).toEqual([['a', 2], ['b', 1], ['a', 1]]);
  });
  it('folds only more than 3 calls; done groups collapsed', () => {
    const g = A().groupCalls(mk(['a', 'a', 'a', 'a', 'b', 'b', 'b']));
    expect(g[0]).toMatchObject({ folded: true, defaultOpen: false, status: 'done' });
    expect(g[1]).toMatchObject({ folded: false });
  });
  it('failed group opens by default, running too', () => {
    const g = A().groupCalls(mk(['a', 'a', 'a', 'a'], ['done', 'failed', 'done', 'done']));
    expect(g[0]).toMatchObject({ status: 'failed', defaultOpen: true, failedCount: 1 });
    expect(A().groupCalls(mk(['a'], ['running']))[0].defaultOpen).toBe(true);
  });
  it('renders folded groups collapsed, failed open, with duration and JSON views', () => {
    const calls = mk(['a', 'a', 'a', 'a'], ['done', 'done', 'done', 'done']);
    const host = document.createElement('div');
    A().renderTimeline(host, A().groupCalls(calls), { now: 100 });
    expect((host.querySelector('details.huf-dsa-group-details') as HTMLDetailsElement).open).toBe(false);
    calls[1].status = 'failed'; (calls[1] as any).args = { x: 1 }; (calls[1] as any).error = 'bad';
    A().renderTimeline(host, A().groupCalls(calls), { now: 100 });
    expect((host.querySelector('details.huf-dsa-group-details') as HTMLDetailsElement).open).toBe(true);
    expect(host.querySelector('.huf-dsa-json pre')?.textContent).toContain('"x": 1');
    expect(host.querySelector('.huf-dsa-group-sum .huf-dsa-dur')?.textContent).toBe('<1s');
    expect(host.querySelector('.huf-dsa-call .huf-dsa-dur')?.textContent).toBe('<1s');
    expect(host.querySelector('.huf-dsa-error')?.textContent).toBe('bad');
  });
});

describe('status label follows the timeline', () => {
  it('formats sub-second durations as <1s', () => {
    expect(A().formatDuration(0)).toBe('<1s');
    expect(A().formatDuration(999)).toBe('<1s');
    expect(A().formatDuration(1500)).toBe('1.5s');
  });
  it('never says Understanding once a tool call exists, even when only polled rows arrived', () => {
    const { tracker } = clockTracker();
    tracker.applyPolled([{ name: 'tc1', tool: 'deskai_get_context', status: 'Completed' }], null);
    expect(tracker.phase().label).not.toMatch(/Understanding/);
  });
  it('the bar does not repeat the running tool name that the timeline row already shows', () => {
    const { c, tracker } = clockTracker();
    const bar = A().renderStatusBar(tracker, { now: () => c.t, tick: false });
    tracker.applyEvent(started('1', 'create_doctype'));
    expect(bar.el.querySelector('.huf-dsa-label')!.textContent).toBe('Working · step 1…');
    expect(bar.el.querySelector('.huf-dsa-label')!.textContent).not.toContain('DocType');
  });
});

describe('stall detection', () => {
  it('is quiet before 20s and reports after', () => {
    expect(A().detectStall(0, 19999).stalled).toBe(false);
    const s = A().detectStall(0, 25000);
    expect(s).toMatchObject({ stalled: true, seconds: 25, label: 'Still working — no new activity for 25s' });
  });
  it('tracker resets the stall clock on events and clears when done', () => {
    const { c, tracker } = clockTracker();
    c.t += 21000;
    expect(tracker.stall().stalled).toBe(true);
    tracker.applyEvent(started('1', 'x'));
    expect(tracker.stall().stalled).toBe(false);
    c.t += 30000;
    expect(tracker.stall().seconds).toBe(30);
    tracker.applyEvent({ type: 'agent_run_status', status: 'Success' });
    expect(tracker.stall().stalled).toBe(false);
  });
  it('status bar shows stall text, announces phase only', () => {
    const { c, tracker } = clockTracker();
    const bar = A().renderStatusBar(tracker, { now: () => c.t, tick: false });
    document.body.append(bar.el);
    const live = bar.el.querySelector('[aria-live="polite"]')!;
    expect(live.textContent).toBe('Understanding request…');
    c.t += 22000; bar.update();
    expect(bar.el.querySelector('.huf-dsa-stall')!.textContent).toContain('Still working');
    expect(live.textContent).toBe('Understanding request…');
    expect(bar.el.querySelector('.huf-dsa-clock')!.getAttribute('aria-hidden')).toBe('true');
    tracker.applyEvent(started('1', 'create_doctype', { name: 'S' }));
    expect(live.textContent).toBe('Creating DocType S…');
    bar.destroy();
  });
});

describe('dedupe and fallback', () => {
  it('dedupes repeated realtime events by tool_call_id', () => {
    const { tracker } = clockTracker();
    tracker.applyEvent(started('1', 'a'));
    tracker.applyEvent(started('1', 'a'));
    tracker.applyEvent(done('1', 'a'));
    tracker.applyEvent(done('1', 'a'));
    expect(tracker.calls()).toHaveLength(1);
    expect(tracker.calls()[0].status).toBe('done');
  });
  it('merges a polled row into the realtime call of the same tool', () => {
    const { c, tracker } = clockTracker();
    tracker.applyEvent(started('llm-1', 'create_doctype', { name: 'S' }));
    c.t += 500;
    tracker.applyPolled([{ name: 'ATC-1', tool: 'create_doctype', status: 'Completed', tool_result: '{"a":1}' }], { name: 'R', status: 'Started' });
    tracker.applyPolled([{ name: 'ATC-1', tool: 'create_doctype', status: 'Completed', tool_result: '{"a":1}' }], { name: 'R', status: 'Started' });
    const calls = tracker.calls();
    expect(calls).toHaveLength(1);
    expect(calls[0]).toMatchObject({ status: 'done', args: { name: 'S' }, result: { a: 1 } });
    expect(calls[0].endedAt - calls[0].startedAt).toBe(500);
  });
  it('polling alone works when no socket: creates calls, completes run, fires onChange only on change', () => {
    const onChange = vi.fn();
    const { tracker } = clockTracker({ onChange });
    const rows = [{ name: 'ATC-1', tool: 'a', status: 'Started' }];
    expect(tracker.applyPolled(rows, { name: 'R', status: 'Started' })).toBe(true);
    expect(tracker.applyPolled(rows, { name: 'R', status: 'Started' })).toBe(false);
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(tracker.phase().phase).toBe('running_tool');
    tracker.applyPolled([{ name: 'ATC-1', tool: 'a', status: 'Failed' }], { name: 'R', status: 'Failed' });
    expect(tracker.calls()[0].status).toBe('failed');
    expect(tracker.isDone()).toBe(true);
  });
  it('backs off polling to 2s when the socket is live', () => {
    expect(A().pollIntervalMs(false)).toBe(700);
    expect(A().pollIntervalMs(true)).toBe(2000);
  });
  it('subscribes to conversation:{id}, filters other runs, unsubscribes on stop', () => {
    const handlers: Record<string, any> = {};
    const realtime = { socket: { connected: true }, on: vi.fn((e, h) => { handlers[e] = h; }), off: vi.fn((e) => { delete handlers[e]; }) };
    const got: any[] = [];
    const rc = A().connectRealtime({ conversationId: 'C1', runId: 'R1', realtime, onEvent: (e: any) => got.push(e) });
    expect(Object.keys(handlers)).toEqual(['conversation:C1']);
    handlers['conversation:C1']({ type: 'tool_call_started', agent_run_id: 'OTHER' });
    handlers['conversation:C1']({ type: 'tool_call_started', agent_run_id: 'R1' });
    expect(got).toHaveLength(1);
    expect(rc.isLive()).toBe(true);
    rc.stop();
    expect(realtime.off).toHaveBeenCalled();
    expect(rc.isLive()).toBe(false);
  });
  it('is not live without a socket client', () => {
    expect(A().connectRealtime({ conversationId: 'C1', realtime: null }).isLive()).toBe(false);
  });
});

describe('assets', () => {
  it('registers files in hooks.py with _versioned', () => {
    expect(hooks).toContain('_versioned("/assets/huf/js/deskai/activity.js")');
    expect(hooks).toContain('_versioned("/assets/huf/css/deskai_status.css")');
  });
});
