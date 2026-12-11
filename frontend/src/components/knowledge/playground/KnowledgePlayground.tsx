/** Retrieval playground (n02): settings beside the query, ranked results, diagnostics rail. */
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { getKnowledgeSources } from '@/services/knowledgeApi';
import type { SearchMode } from '@/services/knowledge/insightsApi';
import { PlaygroundControls } from './PlaygroundControls';
import { PlaygroundResults } from './PlaygroundResults';
import { PlaygroundRail } from './PlaygroundRail';
import { summarizeRun } from './playgroundLogic';
import { usePlayground } from './usePlayground';

export interface KnowledgePlaygroundProps {
  knowledgeSource: string;
  sourceLabel: string;
  initialQuery?: string;
  canWrite: boolean;
}

export function KnowledgePlayground({ knowledgeSource, sourceLabel, initialQuery = '', canWrite }: KnowledgePlaygroundProps) {
  const s = usePlayground(knowledgeSource, initialQuery);
  const [options, setOptions] = useState<Array<{ value: string; label: string }>>([{ value: knowledgeSource, label: sourceLabel }]);
  const autoRan = useRef(false);

  useEffect(() => {
    let alive = true;
    getKnowledgeSources({ limit: 200 })
      .then((res) => {
        const rows = res.items;
        if (alive && rows.length) setOptions(rows.map((r) => ({ value: r.name, label: r.source_name || r.name })));
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  // "Test in playground" links arrive with ?q=: run it once.
  useEffect(() => {
    if (initialQuery && !autoRan.current) {
      autoRan.current = true;
      void s.run(initialQuery);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuery]);

  const supported = useMemo<SearchMode[] | null>(() => (s.runA ? s.runA.modes[knowledgeSource] ?? [] : null), [s.runA, knowledgeSource]);
  const scoreMax = useMemo(() => {
    const top = s.runA ? Math.max(0, ...[...s.runA.results, ...s.runA.excluded].map((r) => r.score)) : 0;
    return top > 1 ? Math.ceil(top) : 1;
  }, [s.runA]);
  const summary = s.runA ? summarizeRun(s.runA.results) : null;
  const ranAgo = s.ranAt ? 'Just ran' : null;

  return (
    <div className="flex min-h-0 flex-1 flex-col lg:flex-row" data-testid="knowledge-playground">
      <aside className="w-full flex-none border-b border-line bg-panel lg:w-[300px] lg:border-b-0 lg:border-r">
        <PlaygroundControls state={s} sourceOptions={options} supportedModes={supported} scoreMax={scoreMax} />
      </aside>
      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex items-center gap-2.5 border-b border-line bg-panel px-5 py-3.5">
          <div className="flex h-8 min-w-0 flex-1 items-center rounded-full border border-line bg-paper px-4 text-ui-text text-steel" aria-live="polite">
            {s.runA && summary
              ? `${ranAgo} · ${summary.count} ${summary.count === 1 ? 'passage' : 'passages'} returned · ${s.runA.excluded.length} below the minimum score`
              : 'No test run yet'}
          </div>
          {s.compare && s.runB && <Badge variant="pill-info">Comparing A and B</Badge>}
          <Button asChild variant="outline" size="sm">
            <Link to={`/knowledge/${encodeURIComponent(knowledgeSource)}`}>Open documents</Link>
          </Button>
        </div>
        <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
          <div className="min-w-0 flex-1 overflow-y-auto px-5 py-3.5">
            <PlaygroundResults
              label={s.compare && s.runB ? 'Variant A' : undefined}
              run={s.runA}
              running={s.running}
              error={s.error}
              minScore={s.a.minScore}
              mode={s.a.mode}
              marks={s.marks}
              onMark={s.mark}
              showSource={s.sources.length > 1}
            />
            {s.compare && s.runB && !s.running && (
              <div className="mt-6" data-testid="variant-b-results">
            <PlaygroundResults
              label="Variant B"
              run={s.runB}
              running={s.running}
              error={s.error}
              minScore={s.b.minScore}
              mode={s.b.mode}
              marks={s.marks}
              onMark={s.mark}
              showSource={s.sources.length > 1}
            />
              </div>
            )}
          </div>
          <aside className="w-full flex-none overflow-y-auto border-t border-line bg-panel lg:w-[290px] lg:border-l lg:border-t-0">
            <PlaygroundRail knowledgeSource={knowledgeSource} runA={s.runA} runB={s.runB} a={s.a} b={s.b} canWrite={canWrite} compare={s.compare} />
          </aside>
        </div>
      </section>
    </div>
  );
}
