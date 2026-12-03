import { Circle, MessageSquare } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useFlowPermissions } from '@/hooks/flow/useFlowPermissions';
import { useNodeAnnotations } from './NodeAnnotationsContext';

/**
 * Small controls pinned to the top-left of a step card: a breakpoint dot (a test run stops before this step; click to
 * switch it on or off) and a comment badge with the number of comments (click to open the thread). Shows nothing
 * when the step has neither and the person cannot add one.
 */
export function NodeMarkers({ id }: { id: string }) {
  const ann = useNodeAnnotations();
  const { canManage } = useFlowPermissions();
  if (!ann) return null;
  const hasBreakpoint = ann.breakpoints.has(id);
  const comments = ann.commentCounts.get(id) ?? 0;
  const showDot = hasBreakpoint || canManage;
  if (!showDot && comments === 0) return null;
  return (
    <div className="absolute -left-2 -top-2 z-10 flex items-center gap-1" data-testid={`flow-node-markers-${id}`}>
      {showDot && (
        <button
          type="button"
          disabled={!canManage}
          aria-pressed={hasBreakpoint}
          aria-label={hasBreakpoint ? 'Remove breakpoint' : 'Add breakpoint'}
          title={hasBreakpoint ? 'Test runs stop before this step. Click to remove.' : 'Stop test runs before this step'}
          data-testid={`flow-node-breakpoint-${id}`}
          data-active={hasBreakpoint ? 'true' : 'false'}
          className={cn(
            'nodrag nopan flex h-5 w-5 items-center justify-center rounded-full border bg-panel transition-opacity focus-visible:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            hasBreakpoint ? 'border-destructive opacity-100' : 'border-line opacity-0 group-hover/card:opacity-100 [.react-flow__node.selected_&]:opacity-100',
          )}
          onClick={(e) => { e.stopPropagation(); void ann.toggleBreakpoint(id); }}
        >
          <Circle className={cn('h-2.5 w-2.5', hasBreakpoint ? 'fill-destructive text-destructive' : 'text-steel')} aria-hidden />
        </button>
      )}
      {comments > 0 && (
        <button
          type="button"
          aria-label={`${comments} ${comments === 1 ? 'comment' : 'comments'}`}
          title="Open the comments on this step"
          data-testid={`flow-node-comments-${id}`}
          className="nodrag nopan flex h-5 items-center gap-0.5 rounded-full border border-line bg-panel px-1.5 text-eyebrow font-medium text-steel focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onClick={(e) => { e.stopPropagation(); ann.revealComments(id); }}
        >
          <MessageSquare className="h-3 w-3" aria-hidden />
          {comments}
        </button>
      )}
    </div>
  );
}
