import { useEffect, useRef } from 'react';
import type { Edge, Node } from 'reactflow';
import { hostConfirm, hostHandles } from '../../../embed/hostUi';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '../../ui/alert-dialog';
import type { FlowNodeData } from '../../../types/flow.types';

/** Asks before a connection is removed (the button on the line and the Delete key both open it). */
export function EdgeDeleteDialog({
  edgeId, nodes, edges, onCancel, onConfirm,
}: {
  edgeId: string | null;
  nodes: Node<FlowNodeData>[];
  edges: Edge[];
  onCancel: () => void;
  onConfirm: (edgeId: string) => void;
}) {
  // Embedded with a host that asks confirms (contract 1.2): the host asks; nothing is drawn in the frame.
  const asked = useRef<string | null>(null);
  useEffect(() => {
    if (!edgeId) { asked.current = null; return; }
    if (asked.current === edgeId) return;
    const answer = hostConfirm('delete_connection');
    if (!answer) return;
    asked.current = edgeId;
    void answer.then((ok) => {
      if (ok) onConfirm(edgeId);
      onCancel();
    });
  }, [edgeId, onCancel, onConfirm]);
  if (edgeId && hostHandles('confirm')) return null;
  const edge = edges.find((ed) => ed.id === edgeId);
  const from = nodes.find((n) => n.id === edge?.source)?.data.label ?? 'the step';
  const to = nodes.find((n) => n.id === edge?.target)?.data.label ?? 'the next step';
  return (
    <AlertDialog open={edgeId !== null} onOpenChange={(open) => !open && onCancel()}>
      <AlertDialogContent data-testid="flow-edge-delete-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle>Remove this connection?</AlertDialogTitle>
          <AlertDialogDescription>
            {`"${from}" will no longer lead to "${to}". The steps stay on the canvas; connect them again or delete the one left over. You can undo this right after.`}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            data-testid="flow-edge-delete-confirm"
            className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
            onClick={() => {
              if (edgeId) onConfirm(edgeId);
              onCancel();
            }}
          >
            Remove connection
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
