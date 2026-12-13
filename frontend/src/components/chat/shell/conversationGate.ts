import type { FrappeError } from '@/lib/frappe-error';

export type GateState =
  | { kind: 'loading' }
  | { kind: 'ok'; status: string }
  | { kind: 'notfound' }
  | { kind: 'error' };

/** True when the failure means the conversation does not exist or the user may not open it. */
export function isMissingOrForbidden(error: unknown): boolean {
  const err = error as (FrappeError & { httpStatus?: number; status?: number }) | null | undefined;
  const text = `${err?.exceptionType ?? ''} ${err?.message ?? ''}`;
  if (/DoesNotExist|PermissionError|NotFound|not found|not permitted|no permission/i.test(text)) return true;
  const status =
    err?.httpStatus ?? err?.status ?? (err?.originalError as { httpStatus?: number; status?: number } | undefined)?.httpStatus ??
    (err?.originalError as { status?: number } | undefined)?.status;
  return status === 403 || status === 404;
}

export function gateFromError(error: unknown): GateState {
  return isMissingOrForbidden(error) ? { kind: 'notfound' } : { kind: 'error' };
}

/** Whether the conversation status is read-only-ish and deserves the Restore banner. */
export function isInactiveStatus(status: string | null | undefined): status is 'Trashed' | 'Archived' {
  return status === 'Trashed' || status === 'Archived';
}
