import { createContext, useContext, type ReactNode } from 'react';
import { useNodeAnnotationsState, type NodeAnnotations, type NodeAnnotationsHooks } from './useNodeAnnotationsState';

const NodeAnnotationsContext = createContext<NodeAnnotations | null>(null);

/** Breakpoints and comments of the open flow, for the cards on the canvas and the comment thread in the side panel. */
export function NodeAnnotationsProvider({ flowId, children, onSelectNode, onShowPanel }: { flowId: string; children: ReactNode } & NodeAnnotationsHooks) {
  const value = useNodeAnnotationsState(flowId, { onSelectNode, onShowPanel });
  return <NodeAnnotationsContext.Provider value={value}>{children}</NodeAnnotationsContext.Provider>;
}

/** Null outside a provider (embedded editor, tests): cards then show no markers. */
export function useNodeAnnotations(): NodeAnnotations | null {
  return useContext(NodeAnnotationsContext);
}
