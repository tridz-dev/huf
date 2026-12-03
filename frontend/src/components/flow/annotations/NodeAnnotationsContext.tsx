import { createContext, useContext, type ReactNode } from 'react';
import { useNodeAnnotationsState, type NodeAnnotations } from './useNodeAnnotationsState';

const NodeAnnotationsContext = createContext<NodeAnnotations | null>(null);

/** Breakpoints and comments of the open flow, for the cards on the canvas and the comment thread in the side panel. */
export function NodeAnnotationsProvider({ flowId, children }: { flowId: string; children: ReactNode }) {
  const value = useNodeAnnotationsState(flowId);
  return <NodeAnnotationsContext.Provider value={value}>{children}</NodeAnnotationsContext.Provider>;
}

/** Null outside a provider (embedded editor, tests): cards then show no markers. */
export function useNodeAnnotations(): NodeAnnotations | null {
  return useContext(NodeAnnotationsContext);
}
