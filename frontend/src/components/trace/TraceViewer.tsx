import { useEffect, useMemo, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import type { TraceContract } from '@/services/trace/traceApi';
import { ancestorIds, buildTraceTree, flattenVisible, initialExpanded } from './buildTree';
import { SpanDetail } from './SpanDetail';
import { TraceTree } from './TraceTree';
import { TraceWaterfall } from './TraceWaterfall';

interface Props {
  trace: TraceContract | null;
  loading?: boolean;
  /** Span id to open and select (deep link); defaults to the server's focus node. */
  focusId?: string | null;
}

export function TraceViewer({ trace, loading, focusId }: Props) {
  const forest = useMemo(() => buildTraceTree(trace?.spans ?? []), [trace]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const target = focusId ?? trace?.focus_id ?? null;

  useEffect(() => {
    const open = initialExpanded(forest, trace?.spans.length ?? 0);
    if (target) {
      ancestorIds(forest, target).forEach((a) => open.add(a));
      setSelectedId(target);
    } else setSelectedId(null);
    setExpanded(open);
  }, [forest, target, trace]);

  if (loading) {
    return <div className="flex items-center gap-2 py-6 text-steel"><Loader2 className="h-4 w-4 animate-spin" />Loading trace...</div>;
  }
  if (!trace || trace.spans.length === 0) {
    return <p className="py-6 text-ui-text text-steel-soft" data-testid="trace-empty">No trace was recorded for this run.</p>;
  }
  const rows = flattenVisible(forest, expanded);
  const toggle = (id: string) =>
    setExpanded((prev) => { const n = new Set(prev); if (!n.delete(id)) n.add(id); return n; });
  const selected = trace.spans.find((s) => s.id === selectedId) ?? null;

  return (
    <div className="space-y-3">
      {trace.legacy && <p className="text-micro text-steel-soft" data-testid="trace-legacy">Built from linked runs; this run predates trace ids.</p>}
      {trace.truncated && (
        <p role="status" className="rounded border border-warning/50 bg-warning/10 p-2 text-micro text-warning" data-testid="trace-truncated">
          This trace is large: showing the first {trace.spans.length} of {trace.total}+ steps.
        </p>
      )}
      <div className="grid gap-4 md:grid-cols-[2fr_1fr]">
        <Tabs defaultValue="tree">
          <TabsList><TabsTrigger value="tree">Tree</TabsTrigger><TabsTrigger value="waterfall">Waterfall</TabsTrigger></TabsList>
          <TabsContent value="tree"><TraceTree rows={rows} expanded={expanded} selectedId={selectedId} onSelect={setSelectedId} onToggle={toggle} /></TabsContent>
          <TabsContent value="waterfall"><TraceWaterfall rows={rows} selectedId={selectedId} onSelect={setSelectedId} /></TabsContent>
        </Tabs>
        <SpanDetail span={selected} />
      </div>
    </div>
  );
}
