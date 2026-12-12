// Mutation-audit backfill (Track-Item: AUDIT-MUT-1): every wording the lane maps, not just one sample.
import { describe, expect, it } from 'vitest';
import { errorReason, MODEL_NOT_FOUND_REASON } from './ingestionLabels';

const KEY = 'Invalid API key or credentials.';
const SIZE = 'The embedding size does not match this source. Change the dimension in Settings and rebuild.';

describe('errorReason wording variants', () => {
  it.each([
    ['litellm.NotFoundError: nope'],
    ['404 model_not_found'],
    ['No such model: foo'],
    ['models/foo is not found'],
    ['model foo does not exist'],
    ['model foo is not available'],
    ['x not found for API version v1'],
  ])('maps %s to the model-not-found reason', (raw) => {
    expect(errorReason(raw)).toBe(MODEL_NOT_FOUND_REASON);
  });

  it('maps both Google key wordings', () => {
    expect(errorReason('API key not valid. Please pass a valid API key.')).toBe(KEY);
    expect(errorReason('error: API_KEY_INVALID')).toBe(KEY);
  });

  it('maps quota wording to rate limited', () => {
    expect(errorReason('You exceeded your current quota')).toBe('Rate limited by the provider. Try again in a few minutes.');
  });

  it('maps vector-size wording to the size sentence', () => {
    expect(errorReason('vector size mismatch')).toBe(SIZE);
    expect(errorReason('expects 1536 values')).toBe(SIZE);
    expect(errorReason('AssertionError')).toBe(SIZE);
  });

  it('checks the model-not-found wording before generic "not supported"', () => {
    expect(errorReason('model foo not found, or is not supported for embedContent')).toBe(MODEL_NOT_FOUND_REASON);
  });

  it('keeps both sizes in a size mismatch', () => {
    expect(errorReason('The embedding size (768) does not match this source (1536). Change it.')).toBe(
      'The embedding size (768) does not match this source (1536). Change the dimension in Settings and rebuild.',
    );
  });
});
