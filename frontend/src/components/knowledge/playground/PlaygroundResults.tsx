/** Centre pane: ranked chunks with scores, the min-score line, Good/Bad marks. */
import { Fragment } from 'react';
import { ThumbsDown, ThumbsUp } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { displaySnippet } from '@/lib/knowledge/displaySnippet';
import { cn } from '@/lib/utils';
import type { PlaygroundChunk, PlaygroundResponse } from '@/services/knowledge/insightsApi';
import { MODE_LABEL, scorePill } from './playgroundLogic';
import { fmtScore, fmtThreshold } from './scoreScale';
import type { Mark } from './usePlayground';

function ChunkRow({
  chunk, rank, all, excluded, mark, onMark, showSource,
}: { chunk: PlaygroundChunk; rank: number; all: number[]; excluded: boolean; mark?: Mark; onMark: (m: Mark) => void; showSource: boolean }) {
  const openEnded = Math.max(0, ...all) > 1;
  const pct = Math.max(0, Math.min(100, (all[0] > 1 ? chunk.score / all[0] : chunk.score) * 100));
  const section = (chunk.metadata?.section ?? chunk.metadata?.heading) as string | undefined;
  return (
    <li
      className={cn('rounded-xl border border-line bg-panel px-3.5 py-3', excluded && 'border-dashed opacity-60')}
      data-testid={excluded ? 'chunk-excluded' : 'chunk'}
    >
      <div className="flex items-center gap-2.5">
        <span className="flex h-5 w-5 flex-none items-center justify-center rounded-full bg-paper-deep font-mono text-meta text-steel">{rank}</span>
        <span className="min-w-0 flex-1 truncate text-ui-text font-semibold text-ink">{chunk.input_title || chunk.title || 'Untitled'}</span>
        <Badge variant={scorePill(chunk.score, all, !excluded)} className="font-mono" title={openEnded ? `Keyword score ${chunk.score} (open-ended scale, not 0 to 1)` : `Raw score ${chunk.score}`}>
          {showSource && <span className="mr-1 font-sans text-steel">{chunk.source}</span>}
          {chunk.score <= 0 ? 'no match' : fmtScore(chunk.score)}
        </Badge>
      </div>
      <svg className="my-2 block h-[3px] w-full" preserveAspectRatio="none" aria-hidden="true">
        <rect width="100%" height="100%" rx="1.5" className="fill-line" />
        <rect width={`${pct}%`} height="100%" rx="1.5" className="fill-signal" />
      </svg>
      <p className="line-clamp-2 text-micro text-steel">{displaySnippet(chunk.text)}</p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {chunk.also_in && chunk.also_in.length > 0 && <span className="rounded-md bg-paper-deep px-1.5 py-0.5 font-mono text-meta text-steel" data-testid="also-in">also in: {chunk.also_in.join(', ')}</span>}
        {section && <span className="rounded-md bg-paper-deep px-1.5 py-0.5 font-mono text-meta text-steel">{section}</span>}
        <span className="flex-1" />
        <Button type="button" size="sm" variant="outline" aria-pressed={mark === 'good'} onClick={() => onMark('good')} className={cn('px-2 text-micro', mark === 'good' && 'border-good bg-good-tint text-good')}>
          <ThumbsUp className="mr-1 h-3 w-3" />
          Good
        </Button>
        <Button type="button" size="sm" variant="outline" aria-pressed={mark === 'bad'} onClick={() => onMark('bad')} className={cn('px-2 text-micro', mark === 'bad' && 'border-destructive bg-destructive-tint text-destructive')}>
          <ThumbsDown className="mr-1 h-3 w-3" />
          Bad
        </Button>
      </div>
    </li>
  );
}

export interface PlaygroundResultsProps {
  run: PlaygroundResponse | null;
  running: boolean;
  error: string | null;
  minScore: number | null;
  mode: string | null;
  marks: Record<string, Mark>;
  onMark: (chunkId: string, m: Mark) => void;
  showSource: boolean;
  /** Heading when two variants are shown (A / B). */
  label?: string;
}

export function PlaygroundResults({ run, running, error, minScore, mode, marks, onMark, showSource, label }: PlaygroundResultsProps) {
  if (running) {
    return (
      <div className="space-y-2" aria-busy="true" data-testid="playground-loading">
        {[0, 1, 2].map((i) => <Skeleton key={i} className="h-24 w-full" />)}
      </div>
    );
  }
  if (error) return <p role="alert" className="text-ui-text text-destructive">{error}</p>;
  if (!run) return <p className="text-ui-text text-steel">Run a test to see which passages come back and how they score.</p>;

  const rows = [...run.results, ...run.excluded];
  const mixed = showSource || new Set(rows.map((r) => r.source)).size > 1;
  // Scores from different backends are not comparable: read each row against its own source.
  const scoresFor = (c: PlaygroundChunk) => (mixed ? rows.filter((r) => r.source === c.source) : rows).map((r) => r.score);
  const applied = run.stats.per_source[0]?.mode_applied;
  return (
    <div>
      <div className="mb-2.5 flex items-center gap-2 text-micro text-steel">
        <b className="font-semibold text-ink">{label ?? 'Results'}</b>
        <span>{mixed ? '' : applied ? `${MODE_LABEL[applied]} ` : mode ? 'Backend default ' : ''}{mixed ? 'ranked across sources · scores differ by source' : rows.some((r) => r.score > 1) ? '· ranked by best word match' : '· ranked by score'}</span>
      </div>
      {run.errors?.map((e) => (
        <p key={e.source} role="alert" className="mb-2 text-ui-text text-destructive" data-testid="search-error">
          {run.errors && run.errors.length > 1 ? `${e.source}: ` : ''}This source could not be searched. {e.reason}
        </p>
      ))}
      {run.results.length === 0 && run.excluded.length === 0 && run.errors?.length ? null : run.results.length === 0 && run.excluded.length === 0 ? (
        <p className="text-ui-text text-steel" data-testid="no-results">No passages came back. See the diagnostics on the right for why.</p>
      ) : (
        <ol className="space-y-2">
          {run.results.map((c, i) => (
            <ChunkRow key={c.chunk_id} chunk={c} rank={i + 1} all={scoresFor(c)} excluded={false} mark={marks[c.chunk_id]} onMark={(m) => onMark(c.chunk_id, m)} showSource={mixed} />
          ))}
          {minScore != null && run.excluded.length > 0 && (
            <li className="flex items-center gap-2.5 py-1 font-mono text-meta text-destructive" data-testid="threshold-line" aria-label={`Min score ${fmtThreshold(minScore)}`}>
              <span className="whitespace-nowrap">MIN SCORE {fmtThreshold(minScore)}</span>
              <span className="flex-1 border-t border-dashed border-destructive/50" aria-hidden="true" />
              <span className="font-sans text-micro text-steel">
                {run.excluded.length} below the minimum score, left out of agent context
              </span>
            </li>
          )}
          {run.excluded.map((c, i) => (
            <Fragment key={c.chunk_id}>
              <ChunkRow chunk={c} rank={run.results.length + i + 1} all={scoresFor(c)} excluded mark={marks[c.chunk_id]} onMark={(m) => onMark(c.chunk_id, m)} showSource={mixed} />
            </Fragment>
          ))}
        </ol>
      )}
    </div>
  );
}
