import { describe, expect, it } from 'vitest';
import { gateFromError, isInactiveStatus, isMissingOrForbidden } from './conversationGate';

describe('conversationGate', () => {
  it('classifies missing and forbidden conversations as not found', () => {
    expect(isMissingOrForbidden({ exceptionType: 'DoesNotExistError' })).toBe(true);
    expect(isMissingOrForbidden({ message: 'Insufficient Permission' })).toBe(false);
    expect(isMissingOrForbidden({ exceptionType: 'PermissionError' })).toBe(true);
    expect(isMissingOrForbidden({ httpStatus: 404 })).toBe(true);
    expect(isMissingOrForbidden({ originalError: { status: 403 } })).toBe(true);
  });
  it('keeps server failures distinct', () => {
    expect(gateFromError({ httpStatus: 500, message: 'boom' })).toEqual({ kind: 'error' });
    expect(gateFromError({ exceptionType: 'DoesNotExistError' })).toEqual({ kind: 'notfound' });
  });
  it('flags trashed and archived only', () => {
    expect(isInactiveStatus('Trashed')).toBe(true);
    expect(isInactiveStatus('Archived')).toBe(true);
    expect(isInactiveStatus('Active')).toBe(false);
    expect(isInactiveStatus(undefined)).toBe(false);
  });
});
