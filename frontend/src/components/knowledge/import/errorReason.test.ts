import { describe, expect, it } from 'vitest';
import { errorReason, itemReason, MODEL_NOT_FOUND_REASON } from './ingestionLabels';

const GEMINI = 'litellm.NotFoundError: GeminiException - models/x is not found for API version v1beta, or is not supported for embedContent';

describe('errorReason', () => {
  it('maps model-not-found consistently, never "not supported" or "address"', () => {
    expect(errorReason(GEMINI)).toBe(MODEL_NOT_FOUND_REASON);
    expect(itemReason({ status: 'Error', error_message: GEMINI })).toBe(MODEL_NOT_FOUND_REASON);
  });
  it('keeps both sizes of a dimension mismatch', () => {
    const m = 'The embedding size (3072) does not match this source (1536). Change the dimension in Settings and rebuild.';
    expect(errorReason(m)).toBe(m);
  });
  it('maps a bare AssertionError to the size message', () => {
    expect(errorReason('AssertionError')).toContain('embedding size');
  });
  it('maps auth, rate limit, quota, timeout', () => {
    expect(errorReason('API key not valid')).toBe('Invalid API key or credentials.');
    expect(errorReason('RateLimitError 429')).toContain('Rate limited');
    expect(errorReason('RESOURCE_EXHAUSTED')).toContain('Rate limited');
    expect(errorReason('Request timed out')).toContain('interrupted');
  });
  it('never echoes raw text', () => {
    expect(errorReason('litellm.APIConnectionError: boom')).toBe('We could not read this file.');
  });
});
