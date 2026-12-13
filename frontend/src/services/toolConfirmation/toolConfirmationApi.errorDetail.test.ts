// @vitest-environment jsdom
import { describe, it, expect } from 'vitest';
import { confirmationErrorMessage } from './toolConfirmationApi';

describe('confirmationErrorMessage detail', () => {
  it('adds the HTTP status and exception for an unrecognised failure', () => {
    expect(confirmationErrorMessage({ httpStatus: 500, exc_type: 'QueryTimeoutError' })).toBe(
      'Could not record your decision. Please try again. (HTTP 500, QueryTimeoutError)'
    );
  });
  it('stays plain when nothing is known and keeps known codes unchanged', () => {
    expect(confirmationErrorMessage(new Error('boom'))).toBe('Could not record your decision. Please try again.');
    expect(confirmationErrorMessage({ message: 'confirmation_expired' })).toMatch(/expired/);
  });
});
