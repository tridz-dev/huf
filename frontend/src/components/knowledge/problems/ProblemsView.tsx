import { useState } from 'react';
import { CheckCircle2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { ErrorState } from '@/components/ui/resource-state';
import { Skeleton } from '@/components/ui/skeleton';
import { retryProblems, type ProblemKind } from '@/services/knowledge/problemsApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { cn } from '@/lib/utils';
import { ProblemGroup } from './ProblemGroup';
import { useProblems } from './useProblems';

const FILTERS: Array<{ key: ProblemKind | 'all'; label: string }> = [
  { key: 'all', label: 'All causes' },
  { key: 'failed', label: 'Failed documents' },
  { key: 'stalled', label: 'Stalled' },
  { key: 'source', label: 'Misconfigured' },
];

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Needs attention: totals, cause filters, grouped problems and a retry-failed-only action. */
export function ProblemsView({ onChanged }: { onChanged?: () => void }) {
  const [kind, setKind] = useState<ProblemKind | 'all'>('all');
  const [expand, setExpand] = useState('');
  const [busy, setBusy] = useState(false);
  const { data, error, loadedAt, reload } = useProblems(expand);

  const retry = async (group = '') => {
    setBusy(true);
    try {
      const r = await retryProblems(group);
      toast.success(`${plural(r.retried, 'document', 'documents')} queued again${r.skipped ? `, ${r.skipped} skipped (no access or already running)` : ''}`);
      await reload();
      onChanged?.();
    } catch (e) {
      toast.error(getFrappeErrorMessage(e) || 'Could not retry. Try again.');
    } finally {
      setBusy(false);
    }
  };

  if (error && !data) {
    return <ErrorState title="Could not load problems" error={error.message} onRetry={() => void reload()} />;
  }
  if (!data) return <Skeleton className="h-64 w-full" />;

  const t = data.totals;
  const retryable = t.failed_documents + t.stalled;
  const groups = data.groups.filter((g) => kind === 'all' || g.kind === kind);
  const stats = [
    [t.failed_documents, t.failed_documents === 1 ? 'failed document' : 'failed documents'],
    [t.stalled, 'stalled'],
    [t.misconfigured, t.misconfigured === 1 ? 'misconfigured source' : 'misconfigured sources'],
    [t.agents_affected, t.agents_affected === 1 ? 'agent affected' : 'agents affected'],
  ] as const;

  return (
    <div className="space-y-4" data-testid="problems-view">
      <div className="flex flex-wrap items-center gap-3">
        <p className="min-w-0 flex-1 text-sm text-steel">
          Everything that stops agents from answering well, grouped by cause.
        </p>
        <Button size="sm" onClick={() => void retry()} disabled={busy || retryable === 0}>
          Retry failed only{retryable > 0 ? ` (${plural(retryable, 'doc', 'docs')})` : ''}
        </Button>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.map(([n, label]) => (
          <div key={label} className="rounded-xl border border-border px-4 py-3">
            <b className="block text-2xl font-semibold tracking-tight text-ink">{n}</b>
            <span className="text-xs text-steel">{label}</span>
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {FILTERS.map((f) => (
          <button
            key={f.key}
            type="button"
            aria-pressed={kind === f.key}
            onClick={() => setKind(f.key)}
            className={cn(
              'rounded-full border px-3 py-1 text-xs',
              kind === f.key ? 'border-ink bg-ink text-paper' : 'border-border text-steel hover:border-ink',
            )}
          >
            {f.label}
          </button>
        ))}
        {loadedAt && <span className="ml-auto text-xs text-steel-soft">Refreshes automatically</span>}
      </div>
      {error && <p className="text-xs text-destructive">Could not refresh. Showing the last result.</p>}
      {groups.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border py-14 text-center">
          <CheckCircle2 className="size-6 text-good" aria-hidden />
          <p className="text-sm font-medium text-ink">Nothing needs attention</p>
          <p className="text-xs text-steel">Every source and document is working.</p>
        </div>
      ) : (
        groups.map((g) => (
          <ProblemGroup
            key={g.id}
            group={g}
            expanded={expand === g.id}
            busy={busy}
            onRetry={() => void retry(g.id)}
            onToggle={() => setExpand(expand === g.id ? '' : g.id)}
          />
        ))
      )}
    </div>
  );
}
