import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { Badge } from '@/components/ui/badge';
import { groupBySource, type Citation } from '@/lib/knowledge/citations';

interface SourcesDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  citations: Citation[];
  /** Citation number to highlight (from a clicked [n] marker). */
  activeN?: number | null;
}

/** n03: every passage the answer drew on, grouped by knowledge source. */
export function SourcesDrawer({ open, onOpenChange, citations, activeN }: SourcesDrawerProps) {
  const groups = groupBySource(citations);
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full max-w-full overflow-y-auto sm:max-w-md" data-testid="sources-drawer">
        <SheetHeader>
          <SheetTitle>Sources ({citations.length})</SheetTitle>
          <SheetDescription>Passages this answer drew on, grouped by knowledge source.</SheetDescription>
        </SheetHeader>
        <div className="mt-4 space-y-5">
          {groups.map((g) => (
            <section key={g.source} className="space-y-2">
              <h3 className="text-ui-text font-medium text-ink">{g.source}</h3>
              <ul className="space-y-2">
                {g.citations.map((c) => (
                  <li
                    key={c.n}
                    id={`source-${c.n}`}
                    className={`min-w-0 rounded-lg border p-3 ${activeN === c.n ? 'bg-muted' : 'bg-card'}`}
                  >
                    <div className="flex min-w-0 items-center gap-2">
                      <Badge variant="secondary" className="shrink-0 rounded-full">{c.n}</Badge>
                      <span className="min-w-0 truncate text-ui-text text-ink">{c.title}</span>
                    </div>
                    {c.snippet && <p className="mt-1.5 break-words text-xs text-steel">{c.snippet}</p>}
                    <p className="mt-1 text-xs text-steel-soft">{c.score <= 1 ? `Match ${Math.round(c.score * 100)}%` : `Score ${c.score.toFixed(2)}`}</p>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}
