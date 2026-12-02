import { ChevronDown, ChevronRight } from 'lucide-react';
import type { CSSProperties, KeyboardEvent } from 'react';
import type { TraceNode } from './buildTree';
import { formatMs } from './buildTree';

const indentStyle = (depth: number): CSSProperties => ({ paddingLeft: depth * 16 });

interface Props {
  rows: TraceNode[];
  expanded: Set<string>;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onToggle: (id: string) => void;
}

export function TraceTree({ rows, expanded, selectedId, onSelect, onToggle }: Props) {
  const onKey = (e: KeyboardEvent, i: number) => {
    const row = rows[i];
    if (e.key === 'ArrowDown' && rows[i + 1]) onSelect(rows[i + 1].span.id);
    else if (e.key === 'ArrowUp' && rows[i - 1]) onSelect(rows[i - 1].span.id);
    else if (e.key === 'ArrowRight' && row.children.length && !expanded.has(row.span.id)) onToggle(row.span.id);
    else if (e.key === 'ArrowLeft' && expanded.has(row.span.id)) onToggle(row.span.id);
    else return;
    e.preventDefault();
  };
  return (
    <ul role="tree" aria-label="Execution trace" className="space-y-0.5">
      {rows.map((n, i) => {
        const open = expanded.has(n.span.id);
        const has = n.children.length > 0;
        return (
          <li
            key={n.span.id}
            role="treeitem"
            aria-level={n.depth + 1}
            aria-expanded={has ? open : undefined}
            aria-selected={selectedId === n.span.id}
            tabIndex={selectedId === n.span.id || (!selectedId && i === 0) ? 0 : -1}
            onClick={() => onSelect(n.span.id)}
            onKeyDown={(e) => onKey(e, i)}
            style={indentStyle(n.depth)}
            className={`flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-ui-text ${selectedId === n.span.id ? 'bg-paper-deep' : 'hover:bg-paper-deep'}`}
          >
            <button
              type="button"
              aria-label={open ? 'Collapse' : 'Expand'}
              tabIndex={-1}
              className={`h-4 w-4 shrink-0 ${has ? '' : 'invisible'}`}
              onClick={(e) => { e.stopPropagation(); onToggle(n.span.id); }}
            >
              {open ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
            </button>
            <span className="text-steel-soft">{n.span.kind}</span>
            <span className="truncate text-ink">{n.span.redacted ? 'Restricted' : n.span.name}</span>
            {!open && has && <span className="text-steel-soft">+{n.descendants}</span>}
            <span className="ml-auto text-steel">{formatMs(n.span.duration_ms)}</span>
          </li>
        );
      })}
    </ul>
  );
}
