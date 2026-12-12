import { call } from '@/lib/frappe-sdk';
import { handleFrappeError } from '@/lib/frappe-error';

/** One comment on a flow node, as huf.ai.flow.api.list_node_comments returns it. */
export interface NodeComment {
  name: string;
  node_id: string;
  content: string;
  owner: string;
  /** ISO time in UTC. */
  creation: string | null;
  /** True when the node is no longer in the flow. */
  orphaned: boolean;
}

/** Comments on each node id, oldest first. Orphaned comments are kept under their old id. */
export function groupNodeComments(comments: NodeComment[]): Map<string, NodeComment[]> {
  const byNode = new Map<string, NodeComment[]>();
  for (const comment of comments) {
    const list = byNode.get(comment.node_id) ?? [];
    list.push(comment);
    byNode.set(comment.node_id, list);
  }
  return byNode;
}

/** Badge count for a node: live comments only, so an orphaned thread does not light up a card. */
export function liveCommentCount(comments: NodeComment[] | undefined): number {
  return (comments ?? []).filter((c) => !c.orphaned).length;
}

/** Ids of nodes that have at least one live comment. Cheap to pass to the canvas as one set. */
export function nodesWithComments(comments: NodeComment[]): Set<string> {
  return new Set(comments.filter((c) => !c.orphaned).map((c) => c.node_id));
}

/** Text the thread box accepts: trimmed, non-empty, within the backend limit. */
export const NODE_COMMENT_MAX_LENGTH = 2000;
export function validateNodeCommentText(text: string): string | null {
  const trimmed = text.trim();
  if (!trimmed) return 'Write a comment first.';
  if (trimmed.length > NODE_COMMENT_MAX_LENGTH) return `Keep comments to ${NODE_COMMENT_MAX_LENGTH} characters.`;
  return null;
}

export async function listNodeComments(flowId: string, nodeId?: string): Promise<NodeComment[]> {
  try {
    const result = await call.get('huf.ai.flow.api.list_node_comments', nodeId ? { flow_id: flowId, node_id: nodeId } : { flow_id: flowId });
    return (result.message as NodeComment[]) ?? [];
  } catch (error) {
    handleFrappeError(error, `Error loading comments for flow ${flowId}`);
    return [];
  }
}

export async function addNodeComment(flowId: string, nodeId: string, content: string): Promise<NodeComment> {
  try {
    const result = await call.post('huf.ai.flow.api.add_node_comment', { flow_id: flowId, node_id: nodeId, content });
    return result.message as NodeComment;
  } catch (error) {
    handleFrappeError(error, 'Could not add the comment');
    throw error;
  }
}
