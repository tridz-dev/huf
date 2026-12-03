import { AlertTriangle } from 'lucide-react';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { cn } from '@/lib/utils';
import type { SourceHealth } from '@/components/agent/knowledge/sourceHealth';
import type { LibrarySort, LibrarySummary } from '@/services/knowledge/libraryApi';

const SORT_LABEL: Record<LibrarySort, string> = {
  attention: 'Needs attention first',
  name: 'Name',
  recent: 'Recently updated',
};

const CHIPS: Array<{ key: SourceHealth; label: (n: number) => string }> = [
  { key: 'broken', label: (n) => `${n} not working` },
  { key: 'attention', label: (n) => `${n} need attention` },
  { key: 'updating', label: (n) => `${n} indexing` },
  { key: 'ready', label: (n) => `${n} ready` },
  { key: 'empty', label: (n) => `${n} empty` },
  { key: 'paused', label: (n) => `${n} paused` },
];

interface Props {
  summary: LibrarySummary;
  health: SourceHealth | 'all';
  sort: LibrarySort;
  onHealth: (h: SourceHealth | 'all') => void;
  onSort: (s: LibrarySort) => void;
}

/** Say the real cause: a broken connection, or documents that could not be read. */
export function attentionHint(s: Pick<LibrarySummary, 'broken' | 'attention'>): string {
  if (s.broken > 0 && s.attention > 0) return 'Check the connection or credentials, and open each source to see which documents could not be read.';
  if (s.attention > 0) return 'Some documents could not be read. Open the source to see which ones; the rest are still searchable.';
  return `Check the connection or credentials to bring ${s.broken === 1 ? 'it' : 'them'} back.`;
}

/** One line of totals; every count is a filter chip. Counts come from the server, not the loaded page. */
export function LibrarySummaryBar({ summary, health, sort, onHealth, onSort }: Props) {
  const problems = summary.broken + summary.attention;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          aria-pressed={health === 'all'}
          onClick={() => onHealth('all')}
          className={cn('rounded-full px-3 py-1 text-sm font-semibold', health === 'all' ? 'bg-ink text-paper' : 'text-ink hover:bg-muted')}
        >
          {summary.total} {summary.total === 1 ? 'source' : 'sources'}
        </button>
        {CHIPS.filter((c) => summary[c.key] > 0).map((c) => (
          <button
            key={c.key}
            type="button"
            aria-pressed={health === c.key}
            onClick={() => onHealth(health === c.key ? 'all' : c.key)}
            className={cn(
              'rounded-full border px-3 py-1 text-xs',
              health === c.key ? 'border-ink bg-ink text-paper' : 'border-border text-steel hover:border-ink',
            )}
          >
            {c.label(summary[c.key])}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-2 text-xs text-steel">
          <span id="library-sort-label">Sort:</span>
          <Select value={sort} onValueChange={(v) => onSort(v as LibrarySort)}>
            <SelectTrigger aria-labelledby="library-sort-label" size="sm" className="w-auto min-w-[10rem] text-xs">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(Object.keys(SORT_LABEL) as LibrarySort[]).map((k) => (
                <SelectItem key={k} value={k}>{SORT_LABEL[k]}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {problems > 0 && (
        <div role="status" className="flex items-center gap-2 rounded-lg border border-border bg-muted px-4 py-2.5 text-sm text-ink">
          <AlertTriangle className="h-4 w-4 flex-shrink-0 text-steel" aria-hidden />
          <span>
            <strong className="font-semibold">
              {problems} {problems === 1 ? 'source needs' : 'sources need'} attention.
            </strong>{' '}
            {attentionHint(summary)}
          </span>
        </div>
      )}
    </div>
  );
}
