import { displaySnippet } from '@/lib/knowledge/displaySnippet';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { Badge } from '@/components/ui/badge';
import { groupBySource, type Citation } from '@/lib/knowledge/citations';
import { isCitedByFilename, splitCited } from '@/lib/knowledge/citedState';

interface SourcesDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  citations: Citation[];
  /** Citation number to highlight (from a clicked [n] marker). */
  activeN?: number | null;
  /** Answer text, for the marker fallback when citations carry no `cited` flag. */
  response?: string;
}

/** n03: every passage the answer drew on, grouped by knowledge source. */
function Passages({ citations, activeN }: { citations: Citation[]; activeN?: number | null }) {
  return (
    <div className="space-y-5">
      {groupBySource(citations).map((g) => (
        <section key={g.source} className="space-y-2">
          <h3 className="text-ui-text font-medium text-ink">{g.source}</h3>
          <ul className="space-y-2">
            {g.citations.map((c) => (
              <li key={c.n} id={`source-${c.n}`} className={`min-w-0 rounded-lg border p-3 ${activeN === c.n ? 'bg-muted' : 'bg-card'}`}>
                <div className="flex min-w-0 items-center gap-2">
                  <Badge variant="secondary" className="shrink-0 rounded-full">{c.n}</Badge>
                  <span className="min-w-0 truncate text-ui-text text-ink">{c.title}</span>
                </div>
                {isCitedByFilename(c) && <p className="mt-1 text-micro text-steel" data-testid="cited-by-filename">Cited by file name</p>}
                {c.snippet && <p className="mt-1.5 break-words text-xs text-steel">{displaySnippet(c.snippet)}</p>}
                <p className="mt-1 text-xs text-steel-soft">{c.score > 1 ? 'Keyword relevance' : 'Score'} {c.score.toFixed(2)}</p>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

/** n03: passages the answer cited, grouped by knowledge source; the rest of what was retrieved sits in a collapsed group. */
export function SourcesDrawer({ open, onOpenChange, citations, activeN, response }: SourcesDrawerProps) {
  const { cited, rest } = splitCited(citations, response);
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full max-w-full overflow-y-auto sm:max-w-md" data-testid="sources-drawer">
        <SheetHeader>
          <SheetTitle>Sources ({cited.length})</SheetTitle>
          <SheetDescription>Passages this answer drew on, grouped by knowledge source.</SheetDescription>
        </SheetHeader>
        <div className="mt-4 space-y-5">
          <Passages citations={cited} activeN={activeN} />
          {rest.length > 0 && (
            <details className="space-y-3" data-testid="also-retrieved" open={rest.some((c) => c.n === activeN)}>
              <summary className="cursor-pointer text-ui-text font-medium text-steel">Also retrieved ({rest.length})</summary>
              <div className="mt-3"><Passages citations={rest} activeN={activeN} /></div>
            </details>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}
