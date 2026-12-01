import { useState } from 'react';
import { BookOpen } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { HoverCard, HoverCardContent, HoverCardTrigger } from '@/components/ui/hover-card';
import { SourcesDrawer } from '@/components/knowledge/SourcesDrawer';
import { useRunKnowledge } from '@/lib/knowledge/useRunKnowledge';

/** Sources(n) footer under an assistant answer, with a hover preview and the full drawer. Renders nothing without citations. */
export function SourcesFooter({ runId }: { runId: string }) {
  const { data } = useRunKnowledge(runId);
  const [open, setOpen] = useState(false);
  const citations = data?.citations ?? [];
  if (!citations.length) return null;
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-1.5" data-testid="sources-footer">
      <HoverCard openDelay={150} closeDelay={0}>
        <HoverCardTrigger asChild>
          <Button type="button" variant="outline" size="sm" className="gap-1.5 rounded-full text-xs" onClick={() => setOpen(true)}>
            <BookOpen className="h-3.5 w-3.5" />
            Sources ({citations.length})
          </Button>
        </HoverCardTrigger>
        <HoverCardContent className="w-80 space-y-2 p-3">
          {citations.slice(0, 3).map((c) => (
            <div key={c.n}>
              <p className="text-ui-text font-medium text-ink">[{c.n}] {c.title}</p>
              <p className="line-clamp-2 text-xs text-steel">{c.snippet}</p>
            </div>
          ))}
          {citations.length > 3 && <p className="text-xs text-steel-soft">and {citations.length - 3} more. Click to open all.</p>}
        </HoverCardContent>
      </HoverCard>
      <SourcesDrawer open={open} onOpenChange={setOpen} citations={citations} />
    </div>
  );
}
