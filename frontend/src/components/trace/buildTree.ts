import type { TraceSpan } from '@/services/trace/traceApi';

export interface TraceNode {
  span: TraceSpan;
  depth: number;
  children: TraceNode[];
  /** Descendant count, this node excluded. */
  descendants: number;
}

/** Above this many spans the tree opens collapsed beyond the first levels. */
export const LAZY_EXPAND_THRESHOLD = 200;
const DEFAULT_OPEN_DEPTH = 1;

const ts = (s: TraceSpan): number => {
  const t = s.started_at ? Date.parse(s.started_at) : NaN;
  return Number.isNaN(t) ? Number.POSITIVE_INFINITY : t;
};

/** Build a forest from the flat list. Orphans (parent not in the page) become roots; cycles are cut. */
export function buildTraceTree(spans: TraceSpan[]): TraceNode[] {
  const seen = new Set<string>();
  const unique = spans.filter((s) => (seen.has(s.id) ? false : (seen.add(s.id), true)));
  const byParent = new Map<string, TraceSpan[]>();
  const roots: TraceSpan[] = [];
  for (const s of unique) {
    const p = s.parent_span_id;
    if (p && p !== s.id && seen.has(p)) byParent.set(p, [...(byParent.get(p) ?? []), s]);
    else roots.push(s);
  }
  const order = (list: TraceSpan[]) => [...list].sort((a, b) => ts(a) - ts(b));
  const visited = new Set<string>();
  const make = (span: TraceSpan, depth: number): TraceNode => {
    visited.add(span.id);
    const children = order(byParent.get(span.id) ?? [])
      .filter((c) => !visited.has(c.id))
      .map((c) => make(c, depth + 1));
    return { span, depth, children, descendants: children.reduce((n, c) => n + 1 + c.descendants, 0) };
  };
  const forest = order(roots).map((r) => make(r, 0));
  // Nodes only reachable through a cycle never became children of a root: surface them as roots.
  for (const s of order(unique)) if (!visited.has(s.id)) forest.push(make(s, 0));
  return forest;
}

/** Ids expanded on first paint: everything for small traces, only the top levels for big ones. */
export function initialExpanded(forest: TraceNode[], total: number): Set<string> {
  const open = new Set<string>();
  const walk = (n: TraceNode) => {
    if (n.children.length && (total <= LAZY_EXPAND_THRESHOLD || n.depth < DEFAULT_OPEN_DEPTH)) open.add(n.span.id);
    n.children.forEach(walk);
  };
  forest.forEach(walk);
  return open;
}

/** Ids of the ancestors of `id`, so a deep link can open its path. */
export function ancestorIds(forest: TraceNode[], id: string): string[] {
  const path: string[] = [];
  const find = (n: TraceNode): boolean => {
    if (n.span.id === id) return true;
    for (const c of n.children) {
      if (find(c)) {
        path.push(n.span.id);
        return true;
      }
    }
    return false;
  };
  forest.some(find);
  return path;
}

/** Visible rows in display order, honouring the expanded set. */
export function flattenVisible(forest: TraceNode[], expanded: Set<string>): TraceNode[] {
  const out: TraceNode[] = [];
  const walk = (n: TraceNode) => {
    out.push(n);
    if (expanded.has(n.span.id)) n.children.forEach(walk);
  };
  forest.forEach(walk);
  return out;
}

export interface WaterfallBar {
  id: string;
  left: number;
  width: number;
}

/** Percent offsets inside the trace window; spans without times collapse to a hairline at 0. */
export function waterfallBars(rows: TraceNode[]): WaterfallBar[] {
  const times = rows.flatMap((r) => {
    const s = Date.parse(r.span.started_at ?? '');
    if (Number.isNaN(s)) return [];
    const e = Date.parse(r.span.ended_at ?? '');
    return [{ s, e: Number.isNaN(e) ? s + (r.span.duration_ms ?? 0) : e }];
  });
  if (!times.length) return rows.map((r) => ({ id: r.span.id, left: 0, width: 0 }));
  const min = Math.min(...times.map((t) => t.s));
  const max = Math.max(...times.map((t) => t.e));
  const total = Math.max(max - min, 1);
  return rows.map((r) => {
    const s = Date.parse(r.span.started_at ?? '');
    if (Number.isNaN(s)) return { id: r.span.id, left: 0, width: 0 };
    const e = Date.parse(r.span.ended_at ?? '');
    const end = Number.isNaN(e) ? s + (r.span.duration_ms ?? 0) : e;
    return { id: r.span.id, left: ((s - min) / total) * 100, width: Math.max(((end - s) / total) * 100, 0.5) };
  });
}

/** App route for a span's source row, or null when it has no page. */
export function spanHref(span: TraceSpan): string | null {
  if (!span.ref || span.redacted) return null;
  const n = encodeURIComponent(span.ref.name);
  if (span.ref.doctype === 'Agent Run') return `/executions/${n}`;
  return null;
}

export function formatMs(ms: number | null | undefined): string {
  if (ms == null) return '';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`;
}
