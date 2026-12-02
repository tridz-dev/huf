import { AlertTriangle, Clock, DatabaseZap } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import type { ProblemGroupData, ProblemKind } from '@/services/knowledge/problemsApi';

const ICON: Record<ProblemKind, typeof Clock> = { failed: AlertTriangle, stalled: Clock, source: DatabaseZap };
const PILL: Record<ProblemKind, 'pill-warning' | 'pill-info' | 'pill-danger'> = {
  failed: 'pill-warning',
  stalled: 'pill-info',
  source: 'pill-danger',
};

interface Props {
  group: ProblemGroupData;
  expanded: boolean;
  busy: boolean;
  onRetry: () => void;
  onToggle: () => void;
}

/** One cause: title + count pill, a reason line, the affected rows and the agents that depend on them. */
export function ProblemGroup({ group, expanded, busy, onRetry, onToggle }: Props) {
  const Icon = ICON[group.kind];
  const noun = group.unit === 'sources' ? (group.count === 1 ? 'source' : 'sources') : group.count === 1 ? 'document' : 'documents';
  const hidden = group.count - group.rows.length;
  return (
    <section className="rounded-xl border border-border bg-card" data-testid={`problem-group-${group.kind}`} aria-label={group.title}>
      <header className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-3">
        <span className="grid size-8 flex-none place-items-center rounded-lg bg-paper-deep text-steel">
          <Icon className="size-4" strokeWidth={1.6} aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold text-ink">
            {group.title}
            <Badge variant={PILL[group.kind]}>
              {group.count} {noun}
            </Badge>
          </h3>
          <p className="text-xs text-steel">{group.detail}</p>
        </div>
        {group.action?.type === 'retry' && (
          <Button size="sm" variant="outline" onClick={onRetry} disabled={busy}>
            {group.action.label}
          </Button>
        )}
      </header>
      {(() => {
        const cols = group.unit === 'documents' ? 'sm:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.4fr)]' : 'sm:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]';
        const heads = group.unit === 'documents' ? ['Document', 'Source', 'Affected agents'] : ['Source', 'Affected agents'];
        return (
          <div role="table" aria-label={group.title}>
            <div role="row" className={`hidden bg-paper px-4 py-2 font-mono text-[10px] uppercase tracking-wider text-steel sm:grid ${cols} gap-4`}>
              {heads.map((h) => (
                <span key={h} role="columnheader">
                  {h}
                </span>
              ))}
            </div>
            {group.rows.map((r) => (
              <div key={r.id} role="row" className={`grid gap-1 border-t border-border px-4 py-2.5 text-sm sm:items-center sm:gap-4 ${cols}`}>
                {group.unit === 'documents' && (
                  <span role="cell" className="min-w-0 truncate font-medium text-ink">
                    {r.document}
                  </span>
                )}
                <span role="cell" className={`min-w-0 truncate ${group.unit === 'documents' ? 'text-steel' : 'font-medium text-ink'}`}>
                  <Link to={`/knowledge/${encodeURIComponent(r.source)}`} className="hover:underline">
                    {r.source_label}
                  </Link>
                </span>
                <span role="cell" className="flex flex-wrap gap-1">
                  {r.agents.length === 0 ? (
                    <span className="text-steel-soft">No agents use it</span>
                  ) : (
                    r.agents.map((a) => (
                      <span key={a} className="rounded-md bg-paper-deep px-1.5 py-0.5 text-xs text-ink">
                        {a}
                      </span>
                    ))
                  )}
                </span>
              </div>
            ))}
          </div>
        );
      })()}
      {(hidden > 0 || expanded) && group.count > 5 && (
        <div className="border-t border-border px-4 py-2 text-xs text-steel">
          <button type="button" className="font-medium text-ink hover:underline" onClick={onToggle}>
            {expanded ? 'Show fewer' : `+ ${hidden} more ${noun}. Show all`}
          </button>
        </div>
      )}
    </section>
  );
}
