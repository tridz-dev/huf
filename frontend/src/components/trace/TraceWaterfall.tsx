import type { TraceNode } from './buildTree';
import { waterfallBars } from './buildTree';

export function TraceWaterfall({ rows, selectedId, onSelect }: { rows: TraceNode[]; selectedId: string | null; onSelect: (id: string) => void }) {
  const bars = waterfallBars(rows);
  return (
    <div role="list" aria-label="Execution waterfall" className="space-y-0.5">
      {rows.map((n, i) => (
        <button
          type="button"
          role="listitem"
          key={n.span.id}
          onClick={() => onSelect(n.span.id)}
          className={`relative block h-6 w-full rounded text-left text-[12px] ${selectedId === n.span.id ? 'bg-paper-deep' : ''}`}
        >
          <span
            className={`absolute top-1 h-4 rounded ${n.span.status === 'error' || n.span.status === 'Failed' ? 'bg-destructive/60' : 'bg-primary/50'}`}
            style={{ left: `${bars[i].left}%`, width: `${bars[i].width}%` }}
          />
          <span className="relative px-2 text-ink">{n.span.redacted ? 'Restricted' : n.span.name}</span>
        </button>
      ))}
    </div>
  );
}
