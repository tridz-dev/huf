import { useEffect } from 'react';
import { useStoreApi } from 'reactflow';

const WRAPPER = '.react-flow__node[role="button"]';

/**
 * React Flow 11 gives every focusable step wrapper `role="button"`, but a step card holds its own buttons (add a step,
 * delete, comments), and a button inside a button is invalid ("nested interactive"). The wrapper keeps its tab stop
 * (arrow-key navigation and Enter-to-open rely on it) and becomes a `group`.
 */
export function retagNodeWrappers(root: ParentNode): number {
  const wrappers = root.querySelectorAll<HTMLElement>(WRAPPER);
  wrappers.forEach((el) => el.setAttribute('role', 'group'));
  return wrappers.length;
}

/** Keeps every step wrapper in the canvas a `group` as steps are added and re-rendered. */
export function NodeWrapperRoles() {
  const store = useStoreApi();
  useEffect(() => {
    const root = store.getState().domNode;
    if (!root) return;
    retagNodeWrappers(root);
    const observer = new MutationObserver(() => retagNodeWrappers(root));
    observer.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['role'] });
    return () => observer.disconnect();
  }, [store]);
  return null;
}
