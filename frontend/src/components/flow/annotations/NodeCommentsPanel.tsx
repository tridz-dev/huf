import { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, MessageSquare, Unlink } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { useFlowPermissions } from '@/hooks/flow/useFlowPermissions';
import { formatAbsoluteTime } from '@/lib/serverTime';
import { NODE_COMMENT_MAX_LENGTH, validateNodeCommentText } from '../canvas/nodeComments';
import { commentText } from './commentText';
import { useNodeAnnotations } from './NodeAnnotationsContext';

/** The thread of one step, under its settings in the side panel: list, and a box to add a comment (editors only). */
export function NodeCommentsPanel({ nodeId }: { nodeId: string }) {
  const ann = useNodeAnnotations();
  const { canManage } = useFlowPermissions();
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const revealTick = ann?.revealTick ?? 0;
  const isOpen = ann?.openNodeId === nodeId;
  // A click on the card's comment badge: bring the thread into view and put focus on it.
  useEffect(() => {
    if (revealTick === 0 || !isOpen) return;
    sectionRef.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    toggleRef.current?.focus({ preventScroll: true });
  }, [revealTick, isOpen]);
  if (!ann) return null;

  const thread = ann.comments.filter((c) => c.node_id === nodeId);
  const open = ann.openNodeId === nodeId;
  const Chevron = open ? ChevronDown : ChevronRight;

  const submit = async () => {
    const problem = validateNodeCommentText(draft);
    if (problem) { setError(problem); return; }
    setBusy(true);
    setError(null);
    try {
      await ann.addComment(nodeId, draft.trim());
      setDraft('');
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : 'Could not add the comment');
    } finally {
      setBusy(false);
    }
  };

  return (
    <section ref={sectionRef} className="shrink-0 border-t border-border bg-card" data-testid="node-comments-panel">
      <button
        ref={toggleRef}
        type="button"
        aria-expanded={open}
        className="flex w-full items-center gap-1.5 px-3.5 py-2 text-left text-sm font-medium text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        data-testid="node-comments-toggle"
        onClick={() => ann.openComments(open ? null : nodeId)}
      >
        <Chevron className="h-4 w-4 text-steel" aria-hidden />
        <MessageSquare className="h-4 w-4 text-steel" aria-hidden />
        Comments
        <span className="ml-auto text-xs font-normal text-steel" data-testid="node-comments-count">{thread.length}</span>
      </button>
      {open && (
        <div className="max-h-[40vh] space-y-3 overflow-y-auto px-3.5 pb-3">
          {ann.commentsError ? (
            <p role="alert" className="text-xs text-destructive" data-testid="node-comments-load-error">{ann.commentsError}</p>
          ) : ann.commentsLoading ? (
            <p className="text-xs text-steel" data-testid="node-comments-loading">Loading comments...</p>
          ) : thread.length === 0 ? (
            <p className="text-xs text-steel" data-testid="node-comments-empty">No comments on this step yet.</p>
          ) : (
            <ul className="space-y-2" data-testid="node-comments-list">
              {thread.map((c) => (
                <li key={c.name} className="rounded-md border border-line bg-paper-deep px-2.5 py-2" data-testid={`node-comment-${c.name}`} data-orphaned={c.orphaned ? 'true' : 'false'}>
                  <div className="flex items-center gap-1.5 text-xs text-steel">
                    <span className="truncate font-medium text-ink">{c.owner}</span>
                    <span className="shrink-0">{formatAbsoluteTime(c.creation)}</span>
                  </div>
                  {c.orphaned && (
                    <p className="mt-1 flex items-center gap-1 text-xs text-warning" data-testid={`node-comment-orphaned-${c.name}`}>
                      <Unlink className="h-3 w-3 shrink-0" aria-hidden /> This step was removed from the flow.
                    </p>
                  )}
                  <p className="mt-1 whitespace-pre-wrap break-words text-sm text-ink">{commentText(c.content)}</p>
                </li>
              ))}
            </ul>
          )}
          {canManage ? (
            <div className="space-y-1.5">
              <Textarea
                value={draft}
                maxLength={NODE_COMMENT_MAX_LENGTH}
                rows={3}
                placeholder="Write a comment"
                aria-label="New comment"
                data-testid="node-comment-input"
                disabled={busy}
                onChange={(e) => { setDraft(e.target.value); if (error) setError(null); }}
              />
              {error && <p role="alert" className="text-xs text-destructive" data-testid="node-comment-error">{error}</p>}
              <Button type="button" size="sm" disabled={busy} data-testid="node-comment-submit" onClick={() => void submit()}>
                Add comment
              </Button>
            </div>
          ) : (
            <p className="text-xs text-steel" data-testid="node-comments-read-only">You can read comments but not add them. Ask a flow editor for edit access.</p>
          )}
        </div>
      )}
    </section>
  );
}
