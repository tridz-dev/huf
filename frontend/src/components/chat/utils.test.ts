import { describe, it, expect } from 'vitest';
import { mapToolStatusToState } from './utils';

describe('mapToolStatusToState', () => {
  it('treats Awaiting Approval like an in-flight call, not streaming input', () => {
    expect(mapToolStatusToState('Awaiting Approval')).toBe('input-available');
  });
});
