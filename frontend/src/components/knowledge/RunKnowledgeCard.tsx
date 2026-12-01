import { useState } from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { SourcesDrawer } from './SourcesDrawer';
import { groupBySource } from '@/lib/knowledge/citations';
import type { RunKnowledge } from '@/lib/knowledge/useRunKnowledge';

/** n04: Knowledge card on run detail, from knowledge_sources_used / chunks_injected / knowledge_citations. */
export function RunKnowledgeCard({ knowledge }: { knowledge: RunKnowledge }) {
  const [open, setOpen] = useState(false);
  const groups = groupBySource(knowledge.citations);
  const names = knowledge.sourcesUsed.length ? knowledge.sourcesUsed : groups.map((g) => g.source);
  const searched = knowledge.citations.length;
  return (
    <Card data-testid="run-knowledge-card">
      <CardHeader>
        <CardTitle>Knowledge</CardTitle>
        <CardDescription>
          {knowledge.chunksInjected > 0
            ? `${knowledge.chunksInjected} passages were included in the prompt.`
            : searched > 0
              ? 'The agent searched its knowledge during this run.'
              : 'Sources attached to this run.'}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <ul className="space-y-2">
          {names.map((name) => {
            const count = groups.find((g) => g.source === name)?.citations.length ?? 0;
            return (
              <li key={name} className="flex items-center justify-between gap-3 text-ui-text">
                <span className="truncate text-ink">{name}</span>
                <Badge variant="secondary" className="rounded-full">
                  {count > 0 ? `${count} cited` : 'Included'}
                </Badge>
              </li>
            );
          })}
          {knowledge.skipped.map((k) => (
            <li key={`skip-${k.source}`} className="space-y-0.5 text-ui-text">
              <div className="flex items-center justify-between gap-3">
                <span className="truncate text-ink">{k.source}</span>
                <Badge variant="outline" className="rounded-full">Skipped</Badge>
              </div>
              <p className="text-xs text-steel">{k.reason}</p>
            </li>
          ))}
        </ul>
        {searched > 0 && (
          <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>
            View sources ({searched})
          </Button>
        )}
        <SourcesDrawer open={open} onOpenChange={setOpen} citations={knowledge.citations} />
      </CardContent>
    </Card>
  );
}
