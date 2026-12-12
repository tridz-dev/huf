import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Unlink } from 'lucide-react';
import { formatAbsoluteTime } from '@/lib/serverTime';
import { groupNodeComments } from '../canvas/nodeComments';
import { commentText } from './commentText';
import { useNodeAnnotations } from './NodeAnnotationsContext';

/**
 * Flow-level, read-only list of comments left on steps that were later removed, grouped by the removed step id.
 * Hidden when there are none, and when the comments could not be read (no read access to the flow).
 */
export function RemovedStepComments() {
  const ann = useNodeAnnotations();
  const [open, setOpen] = useState(false);
  const groups = useMemo(() => {
    const orphans = (ann?.comments ?? []).filter((c) => c.orphaned);
    return [...groupNodeComments(orphans).entries()];
  }, [ann?.comments]);
  const total = groups.reduce((n, [, list]) => n + list.length, 0);
  if (!ann || ann.commentsError || total === 0) return null;
  const Chevron = open ? ChevronDown : ChevronRight;

  return (
    <section className="w-full border-t border-border pt-2 text-left" data-testid="removed-step-comments">
      <button
        type="button"
        aria-expanded={open}
        className="flex w-full items-center gap-1.5 py-1.5 text-sm font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        data-testid="removed-step-comments-toggle"
        onClick={() => { if (!open) void ann.reloadComments(); setOpen((v) => !v); }}
      >
        <Chevron className="h-4 w-4 text-steel" aria-hidden />
        Removed steps&apos; comments
        <span className="ml-auto rounded-full bg-muted px-1.5 text-xs font-normal text-steel" data-testid="removed-step-comments-count" aria-label={`${total} comments`}>{total}</span>
      </button>
      {open && (
        <div className="max-h-[40vh] space-y-3 overflow-y-auto pb-2" data-testid="removed-step-comments-list">
          {groups.map(([nodeId, list]) => (
            <div key={nodeId} data-testid={`removed-step-group-${nodeId}`}>
              <p className="truncate text-xs font-medium text-steel" title={nodeId}>Step {nodeId}</p>
              <ul className="mt-1 space-y-2">
                {list.map((c) => (
                  <li key={c.name} className="rounded-md border border-line bg-paper-deep px-2.5 py-2" data-testid={`removed-comment-${c.name}`}>
                    <div className="flex items-center gap-1.5 text-xs text-steel">
                      <span className="truncate font-medium text-ink">{c.owner}</span>
                      <span className="shrink-0">{formatAbsoluteTime(c.creation)}</span>
                    </div>
                    <p className="mt-1 flex items-center gap-1 text-xs text-warning">
                      <Unlink className="h-3 w-3 shrink-0" aria-hidden /> This step was removed from the flow.
                    </p>
                    <p className="mt-1 whitespace-pre-wrap break-words text-sm text-ink">{commentText(c.content)}</p>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
