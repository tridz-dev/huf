import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { SourcesDrawer } from './SourcesDrawer';
import { groupBySource } from '@/lib/knowledge/citations';
import { citedSet, isCitedByFilename } from '@/lib/knowledge/citedState';
import type { RunKnowledge } from '@/lib/knowledge/useRunKnowledge';

/** Score bar width in tenths (static classes so Tailwind keeps them). */
const BAR_W = ['w-0', 'w-[10%]', 'w-[20%]', 'w-[30%]', 'w-[40%]', 'w-[50%]', 'w-[60%]', 'w-[70%]', 'w-[80%]', 'w-[90%]', 'w-full'];

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div>
      <p className="text-micro text-steel">{label}</p>
      <p className="text-lg font-semibold text-ink">{value}</p>
    </div>
  );
}

/** n04 / c12: what the agent retrieved on this run and what made it into the answer. */
export function RunKnowledgeCard({ knowledge }: { knowledge: RunKnowledge }) {
  const [open, setOpen] = useState(false);
  const groups = groupBySource(knowledge.citations);
  const skippedNames = new Set(knowledge.skipped.map((k) => k.source));
  const names = (knowledge.sourcesUsed.length ? knowledge.sourcesUsed : groups.map((g) => g.source)).filter((n) => !skippedNames.has(n));
  const retrieved = knowledge.citations.length;
  const cited = citedSet(knowledge.citations, knowledge.response);
  return (
    <Card data-testid="run-knowledge-card">
      <CardHeader>
        <CardTitle>Knowledge</CardTitle>
        <CardDescription>What the agent retrieved for this run, and what made it into the answer.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap gap-x-8 gap-y-3">
          <Stat label="Sources searched" value={names.length} />
          <Stat label="Passages retrieved" value={retrieved} />
          {knowledge.chunksInjected > 0 && <Stat label="Passages injected" value={knowledge.chunksInjected} />}
          {retrieved > 0 && <Stat label="Cited in answer" value={`${cited.size} of ${retrieved}`} />}
        </div>

        <ul className="flex flex-wrap gap-2">
          {names.map((name) => {
            const count = groups.find((g) => g.source === name)?.citations.length ?? 0;
            return (
              <li key={name}>
                <Link to={`/knowledge/${encodeURIComponent(name)}`} className="inline-flex items-center gap-1.5 rounded-full bg-paper-deep px-3 py-1 text-ui-text text-ink hover:bg-line">
                  {name}
                  <span className="font-mono text-micro text-steel">{count > 0 ? `${count} ${count === 1 ? 'passage' : 'passages'}` : 'included'}</span>
                </Link>
              </li>
            );
          })}
        </ul>
        {knowledge.skipped.length > 0 && (
          <ul className="space-y-2">
            {knowledge.skipped.map((k) => (
              <li key={`skip-${k.source}`} className="flex flex-wrap items-center gap-2 text-ui-text">
                <span className="text-ink">{k.source}</span>
                <Badge variant="pill-warning">Skipped</Badge>
                <span className="text-xs text-steel">{k.reason}</span>
              </li>
            ))}
          </ul>
        )}

        {retrieved > 0 && (
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Retrieved passages table">
            <table className="w-full min-w-[32rem] text-ui-text" data-testid="run-chunks">
              <caption className="pb-1 text-left font-mono text-micro uppercase tracking-wide text-steel">Passages</caption>
              <thead>
                <tr className="border-b border-line text-left font-mono text-micro uppercase tracking-wide text-steel">
                  <th className="py-1.5 pr-3 font-normal">Document</th>
                  <th className="py-1.5 pr-3 font-normal">Score</th>
                  <th className="py-1.5 text-right font-normal">Cited</th>
                </tr>
              </thead>
              <tbody>
                {knowledge.citations.map((c) => (
                  <tr key={c.n} className="border-b border-line last:border-b-0">
                    <td className="py-2 pr-3">
                      <p className="text-ink">{c.title}{c.ref ? ` · ${c.ref}` : ''}</p>
                      <p className="text-micro text-steel">{c.source}</p>
                    </td>
                    <td className="py-2 pr-3">
                      <span className="inline-flex items-center gap-2">
                        <span aria-hidden="true" className="h-1.5 w-12 overflow-hidden rounded-full bg-paper-deep"><span className={`block h-full bg-signal ${BAR_W[Math.round(Math.min(1, Math.max(0, c.score)) * 10)]}`} /></span>
                        <span className="font-mono text-xs text-ink" title={c.score > 1 ? 'Keyword relevance: open-ended scale, not 0 to 1' : undefined}>{c.score > 1 ? `keyword relevance ${c.score.toFixed(2)}` : c.score.toFixed(2)}</span>
                      </span>
                    </td>
                    <td className="py-2 text-right">
                      {cited.has(c.n) ? <span className="inline-flex flex-col items-end gap-0.5"><Badge variant="pill-success">[{c.n}] cited</Badge>{isCitedByFilename(c) && <span className="text-micro text-steel">cited by file name</span>}</span> : <Badge variant="pill-neutral">Not cited</Badge>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {retrieved > 0 && (
          <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>View sources ({retrieved})</Button>
        )}
        <SourcesDrawer open={open} onOpenChange={setOpen} citations={knowledge.citations} response={knowledge.response} />
      </CardContent>
    </Card>
  );
}
