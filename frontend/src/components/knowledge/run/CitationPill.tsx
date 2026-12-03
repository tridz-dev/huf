import { Link } from 'react-router-dom';
import { ExternalLink } from 'lucide-react';
import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card';
import { displaySnippet } from '@/lib/knowledge/displaySnippet';
import type { Citation } from '@/lib/knowledge/citations';

/** Inline `[n]` pill with the passage card: document, matched snippet, relevance and an Open passage link (mockup c11). */
export function CitationPill({ n, citation }: { n: number; citation?: Citation }) {
  const label = citation ? `Citation ${n}: ${citation.title}` : `Citation ${n}`;
  const pill = (
    <button type="button" data-testid="citation-pill" disabled={!citation} aria-label={label}
      className="mx-0.5 inline-flex h-[18px] whitespace-nowrap min-w-[18px] cursor-default items-center justify-center rounded-full bg-signal/15 px-1 align-baseline text-micro font-semibold text-signal-ink hover:bg-signal hover:text-paper focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-signal">
      {n}
    </button>
  );
  if (!citation) return pill;
  return (
    <HoverCard openDelay={100} closeDelay={80}>
      <HoverCardTrigger asChild>{pill}</HoverCardTrigger>
      <HoverCardContent className="w-80 space-y-2 p-3">
        <div className="flex items-start justify-between gap-2">
          <p className="min-w-0 truncate text-ui-text font-semibold text-ink">{citation.title}</p>
          <span className={citation.score > 1 ? 'shrink-0 rounded bg-paper-deep px-1.5 font-mono text-micro text-steel' : 'shrink-0 rounded bg-good-tint px-1.5 font-mono text-micro text-good'} title={citation.score > 1 ? 'Keyword relevance: open-ended scale, not 0 to 1' : undefined}>
            {citation.score > 1 ? `keyword relevance ${citation.score.toFixed(2)}` : citation.score.toFixed(2)}
          </span>
        </div>
        {citation.snippet && <p className="rounded-md bg-paper-deep px-2.5 py-2 text-xs leading-relaxed text-ink">&ldquo;{displaySnippet(citation.snippet)}&rdquo;</p>}
        <div className="flex items-center justify-between gap-2 text-micro text-steel">
          <span className="truncate">{[citation.source, citation.ref].filter(Boolean).join(' · ')}</span>
          {citation.source && (
            <Link to={`/knowledge/${encodeURIComponent(citation.source)}`} className="inline-flex shrink-0 items-center gap-1 font-medium text-signal-ink">
              Open passage <ExternalLink aria-hidden="true" className="h-3 w-3" />
            </Link>
          )}
        </div>
      </HoverCardContent>
    </HoverCard>
  );
}
