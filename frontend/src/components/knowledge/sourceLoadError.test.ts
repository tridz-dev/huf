import { describe, expect, it } from 'vitest';
import { classifySourceLoadError } from './sourceLoadError';

describe('classifySourceLoadError', () => {
  it('detects missing docs', () => {
    expect(classifySourceLoadError({ exceptionType: 'DoesNotExistError' }).kind).toBe('not_found');
    expect(classifySourceLoadError({ httpStatus: 404 }).kind).toBe('not_found');
  });
  it('detects permission errors', () => {
    expect(classifySourceLoadError({ exceptionType: 'PermissionError' }).kind).toBe('forbidden');
  });
  it('falls back to failed', () => {
    expect(classifySourceLoadError(new Error('network down')).kind).toBe('failed');
  });
});
