import { useState } from 'react';
import { BookOpen } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { SourcesDrawer } from '@/components/knowledge/run/SourcesDrawer';
import { groupBySource } from '@/lib/knowledge/citations';
import { citedSet } from '@/lib/knowledge/citedState';
import { hasKnowledge, useRunKnowledge } from '@/lib/knowledge/useRunKnowledge';
import { SkippedSourcesNote } from './SkippedSourcesNote';
import { useAgentKnows } from '@/components/knowledge/mention/useAgentKnows';

/**
 * Under an assistant answer (mockup c11): "Sources (n)" opens the drawer, "Grounded in X" names the source that backed
 * the answer, and an answer that used none says so when the agent does have knowledge. Renders nothing otherwise.
 * The text of a failed run is an error message, so nothing is said about what backs it.
 */
export function SourcesFooter({ runId }: { runId: string }) {
  const { data } = useRunKnowledge(runId);
  const [open, setOpen] = useState(false);
  const knows = useAgentKnows(data && !data.failed && !hasKnowledge(data) ? data.agent : undefined);
  if (!data) return null;
  const citations = data.citations;
  if (!hasKnowledge(data)) {
    if (data.failed || !knows.length) return null;
    return (
      <div className="mt-1.5" data-testid="no-sources-note">
        <span className="inline-flex items-center rounded-full border border-warning/30 bg-warning-tint px-2.5 py-0.5 text-micro text-warning">
          No sources used &middot; from general model knowledge
        </span>
      </div>
    );
  }
  const citedCount = citedSet(citations, data.response).size;
  const grounded = data.sourcesUsed.length ? data.sourcesUsed : groupBySource(citations).map((g) => g.source);
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-1.5" data-testid="sources-footer">
      {citations.length > 0 && (
        <Button type="button" variant="outline" size="sm" className="gap-1.5 rounded-full border-signal/30 bg-signal/5 text-xs text-signal-ink" onClick={() => setOpen(true)}>
          <BookOpen className="h-3.5 w-3.5" />
          {citedCount > 0 ? `Sources (${citedCount})` : `Retrieved passages (${citations.length})`}
        </Button>
      )}
      {!data.failed && grounded.length > 0 && (
        <span data-testid="grounded-in" className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs text-steel">
          <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-good" />
          Grounded in <b className="font-semibold text-ink">{grounded[0]}</b>{grounded.length > 1 ? ` +${grounded.length - 1}` : ''}
        </span>
      )}
      <SkippedSourcesNote skipped={data.skipped} />
      <SourcesDrawer open={open} onOpenChange={setOpen} citations={citations} response={data.response} />
    </div>
  );
}
