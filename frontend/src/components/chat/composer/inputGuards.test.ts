import { describe, expect, it } from 'vitest';
import { micErrorMessage } from './inputGuards';

describe('micErrorMessage (V3-10)', () => {
  it('explains how to allow a blocked microphone', () => {
    expect(micErrorMessage({ name: 'NotAllowedError' })).toMatch(/Allow it/);
    expect(micErrorMessage(new DOMException('x', 'NotAllowedError'))).toMatch(/blocked/);
  });
  it('covers missing and busy devices and unknown errors', () => {
    expect(micErrorMessage({ name: 'NotFoundError' })).toMatch(/No microphone/);
    expect(micErrorMessage({ name: 'NotReadableError' })).toMatch(/in use/);
    expect(micErrorMessage(new Error('boom'))).toMatch(/Could not start recording/);
  });
});
