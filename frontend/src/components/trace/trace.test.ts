import { describe, expect, it, vi } from 'vitest';
import type { TraceSpan } from '@/services/trace/traceApi';
import { ancestorIds, buildTraceTree, flattenVisible, initialExpanded, spanHref, waterfallBars } from './buildTree';

const sp = (id: string, parent: string | null, t: string, over: Partial<TraceSpan> = {}): TraceSpan => ({
  id, kind: 'span', parent_span_id: parent, name: id, started_at: `2026-01-01T00:00:${t}Z`, ended_at: `2026-01-01T00:00:${String(+t + 5).padStart(2, '0')}Z`, ...over,
});

describe('buildTraceTree', () => {
  it('nests flow > subflow > agent > tool and orders by start', () => {
    const f = buildTraceTree([sp('tool', 'agent', '03'), sp('flow', null, '00'), sp('agent', 'sub', '02'), sp('sub', 'flow', '01'), sp('b', 'flow', '09')]);
    expect(f).toHaveLength(1);
    expect(f[0].children.map((c) => c.span.id)).toEqual(['sub', 'b']);
    expect(f[0].descendants).toBe(4);
    expect(ancestorIds(f, 'tool')).toEqual(['agent', 'sub', 'flow']);
  });
  it('treats orphans as roots and survives cycles and duplicates', () => {
    const f = buildTraceTree([sp('a', 'zzz', '00'), sp('x', 'y', '01'), sp('y', 'x', '02'), sp('a', null, '03'), sp('s', 's', '04')]);
    const all = flattenVisible(f, new Set(f.flatMap(function walk(n): string[] { return [n.span.id, ...n.children.flatMap(walk)]; })));
    expect(new Set(all.map((n) => n.span.id))).toEqual(new Set(['a', 'x', 'y', 's']));
  });
  it('handles empty input', () => expect(buildTraceTree([])).toEqual([]));
});

describe('expansion', () => {
  it('opens everything for small traces and only the top level for large ones', () => {
    const f = buildTraceTree([sp('r', null, '00'), sp('c', 'r', '01'), sp('g', 'c', '02')]);
    expect(initialExpanded(f, 3)).toEqual(new Set(['r', 'c']));
    expect(initialExpanded(f, 500)).toEqual(new Set(['r']));
    expect(flattenVisible(f, initialExpanded(f, 500)).map((n) => n.span.id)).toEqual(['r', 'c']);
  });
});

describe('waterfall and links', () => {
  it('positions bars within the trace window and tolerates missing times', () => {
    const f = buildTraceTree([sp('r', null, '00', { ended_at: '2026-01-01T00:00:10Z' }), sp('c', 'r', '05', { ended_at: '2026-01-01T00:00:10Z' }), { id: 'n', kind: 'span', parent_span_id: 'r', name: 'n' }]);
    const bars = waterfallBars(flattenVisible(f, new Set(['r'])));
    expect(bars[0]).toMatchObject({ left: 0, width: 100 });
    expect(bars.find((b) => b.id === 'c')).toMatchObject({ left: 50, width: 50 });
    expect(bars.find((b) => b.id === 'n')).toMatchObject({ left: 0, width: 0 });
  });
  it('links only readable Agent Run refs', () => {
    expect(spanHref(sp('a', null, '00', { ref: { doctype: 'Agent Run', name: 'R 1' } }))).toBe('/executions/R%201');
    expect(spanHref(sp('a', null, '00', { ref: { doctype: 'Agent Tool Call', name: 'T' } }))).toBeNull();
    expect(spanHref({ id: 'x', kind: 'k', redacted: true })).toBeNull();
  });
});

describe('getTrace', () => {
  it('returns null on error, bad shape and newer schema; otherwise the contract', async () => {
    const get = vi.fn();
    vi.resetModules();
    vi.doMock('@/lib/frappe-sdk', () => ({ call: { get } }));
    const { getTrace } = await import('@/services/trace/traceApi');
    get.mockRejectedValueOnce(new Error('403'));
    expect(await getTrace('R1')).toBeNull();
    get.mockResolvedValueOnce({ message: { nope: 1 } });
    expect(await getTrace('R1')).toBeNull();
    get.mockResolvedValueOnce({ message: { schema_version: 99, spans: [] } });
    expect(await getTrace('R1')).toBeNull();
    get.mockResolvedValueOnce({ message: { schema_version: 1, spans: [] } });
    expect(await getTrace('R1')).toMatchObject({ spans: [] });
    expect(await getTrace('')).toBeNull();
  });
});
