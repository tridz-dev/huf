import { toast } from 'sonner';
import { getFrappeErrorMessage } from '@/lib/frappe-error';

export type MenuConversationStatus = 'Active' | 'Archived' | 'Trashed';

export type LifecycleAction = 'archive' | 'trash' | 'restore' | 'delete';

/** Which lifecycle entries the menu offers for a conversation in `status`. */
export function lifecycleActionsFor(status: string | null | undefined): LifecycleAction[] {
  if (status === 'Trashed') return ['restore', 'delete'];
  if (status === 'Archived') return ['restore', 'trash', 'delete'];
  return ['archive', 'trash'];
}

export const TARGET_STATUS: Record<Exclude<LifecycleAction, 'delete'>, MenuConversationStatus> = {
  archive: 'Archived',
  trash: 'Trashed',
  restore: 'Active',
};

/**
 * Runs a menu action; on failure shows a toast with the server's message and
 * returns false so the caller leaves its UI untouched. Never throws.
 */
export async function runConversationAction(
  fn: () => Promise<unknown>,
  failureTitle: string,
  notify: Pick<typeof toast, 'error'> = toast
): Promise<boolean> {
  try {
    await fn();
    return true;
  } catch (error) {
    notify.error(failureTitle, { description: getFrappeErrorMessage(error) });
    return false;
  }
}
