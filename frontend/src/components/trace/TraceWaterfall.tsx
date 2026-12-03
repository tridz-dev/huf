import type { CSSProperties } from 'react';
import type { TraceNode } from './buildTree';
import { waterfallBars } from './buildTree';

const barStyle = (b: { left: number; width: number }): CSSProperties => ({ left: `${b.left}%`, width: `${b.width}%` });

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
          className={`relative block h-6 w-full rounded text-left text-micro ${selectedId === n.span.id ? 'bg-paper-deep' : ''}`}
        >
          <span
            className={`absolute top-1 h-4 rounded ${n.span.status === 'error' || n.span.status === 'Failed' ? 'bg-destructive/60' : 'bg-primary/50'}`}
            style={barStyle(bars[i])}
          />
          <span className="relative px-2 text-ink">{n.span.redacted ? 'Restricted' : n.span.name}</span>
        </button>
      ))}
    </div>
  );
}
