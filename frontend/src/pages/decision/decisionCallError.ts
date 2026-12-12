import type { FrappeError } from '@/lib/frappe-error';

export type DecisionCallLoadFailure = 'no-access' | 'not-found' | 'other';

const NO_ACCESS = /not allowed via controller|not permitted|no permission|insufficient permission|permission ?error/i;
const NOT_FOUND = /does ?not ?exist|not ?found/i;

/**
 * Sort a failed Decision Call load into what the person should see. The server refuses another
 * user's call with a PermissionError ("Not allowed via controller permission check"), which is a
 * "this call is not yours" case, not something to print raw; a missing call is a "not found".
 */
export function classifyDecisionCallError(error: unknown): DecisionCallLoadFailure {
  const err = error as (FrappeError & { exc_type?: string }) | null | undefined;
  const kind = `${err?.exceptionType ?? ''} ${err?.exc_type ?? ''}`;
  const text = `${kind} ${err?.message ?? ''}`;
  if (/PermissionError/.test(kind) || NO_ACCESS.test(text)) return 'no-access';
  if (/DoesNotExistError/.test(kind) || NOT_FOUND.test(text)) return 'not-found';
  return 'other';
}
