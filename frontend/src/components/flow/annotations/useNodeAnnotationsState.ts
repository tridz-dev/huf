import { useCallback, useEffect, useMemo, useState } from 'react';
import { addNodeComment, groupNodeComments, listNodeComments, type NodeComment } from '../canvas/nodeComments';
import { getBreakpoints, setBreakpoint } from '@/services/trace/flowDebugApi';

export interface NodeAnnotations {
  flowId: string;
  /** Node ids that stop a test run before they run. */
  breakpoints: ReadonlySet<string>;
  /** Live comment count per node id (orphaned comments are not counted). */
  commentCounts: ReadonlyMap<string, number>;
  comments: NodeComment[];
  commentsError: string | null;
  commentsLoading: boolean;
  breakpointError: string | null;
  /** The node whose thread is open in the side panel, if any. */
  openNodeId: string | null;
  openComments: (nodeId: string | null) => void;
  toggleBreakpoint: (nodeId: string) => Promise<void>;
  addComment: (nodeId: string, content: string) => Promise<void>;
}

const message = (error: unknown, fallback: string) => (error instanceof Error && error.message ? error.message : fallback);

/** Loads the breakpoints and node comments of one flow and holds the thread that is open. Each load fails alone and quietly. */
export function useNodeAnnotationsState(flowId: string): NodeAnnotations {
  const [breakpoints, setBreakpoints] = useState<string[]>([]);
  const [comments, setComments] = useState<NodeComment[]>([]);
  const [commentsError, setCommentsError] = useState<string | null>(null);
  const [commentsLoading, setCommentsLoading] = useState(true);
  const [breakpointError, setBreakpointError] = useState<string | null>(null);
  const [openNodeId, setOpenNodeId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setCommentsLoading(true);
    setCommentsError(null);
    setBreakpoints([]);
    setComments([]);
    setOpenNodeId(null);
    // A person who may not debug just sees no breakpoints; a comment read that fails shows its reason in the panel.
    listNodeComments(flowId)
      .then((rows) => { if (!cancelled) setComments(rows); })
      .catch((e) => { if (!cancelled) setCommentsError(message(e, 'Could not load comments')); })
      .finally(() => { if (!cancelled) setCommentsLoading(false); });
    getBreakpoints(flowId)
      .then((ids) => { if (!cancelled) setBreakpoints(ids); })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [flowId]);

  const toggleBreakpoint = useCallback(async (nodeId: string) => {
    setBreakpointError(null);
    try {
      setBreakpoints(await setBreakpoint(flowId, nodeId, !breakpoints.includes(nodeId)));
    } catch (e) {
      setBreakpointError(message(e, 'Could not change the breakpoint'));
    }
  }, [flowId, breakpoints]);

  const addComment = useCallback(async (nodeId: string, content: string) => {
    const created = await addNodeComment(flowId, nodeId, content);
    setComments((prev) => [...prev, created]);
  }, [flowId]);

  return useMemo(() => {
    const counts = new Map<string, number>();
    groupNodeComments(comments).forEach((list, id) => {
      const live = list.filter((c) => !c.orphaned).length;
      if (live) counts.set(id, live);
    });
    return {
      flowId,
      breakpoints: new Set(breakpoints),
      commentCounts: counts,
      comments,
      commentsError,
      commentsLoading,
      breakpointError,
      openNodeId,
      openComments: setOpenNodeId,
      toggleBreakpoint,
      addComment,
    };
  }, [flowId, breakpoints, comments, commentsError, commentsLoading, breakpointError, openNodeId, toggleBreakpoint, addComment]);
}
