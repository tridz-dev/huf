// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { isMessageNotYetStored, isPersistedMessageId, submitWithStoreRetry } from './feedbackRetry';

const notStored = Object.assign(new Error('Could not find Agent Message 7tcoitspn0'), { exceptionType: 'LinkValidationError' });

describe('feedbackRetry', () => {
  it('tells local placeholder ids from stored ones', () => {
    expect(isPersistedMessageId('assistant-1765555555555')).toBe(false);
    expect(isPersistedMessageId(undefined)).toBe(false);
    expect(isPersistedMessageId('7tcoitspn0')).toBe(true);
  });
  it('recognises the not-yet-stored link error', () => {
    expect(isMessageNotYetStored(notStored)).toBe(true);
    expect(isMessageNotYetStored(new Error('Could not find Agent Message X'))).toBe(true);
    expect(isMessageNotYetStored(new Error('Not permitted'))).toBe(false);
  });
  it('retries quietly until the row exists', async () => {
    const attempt = vi.fn().mockRejectedValueOnce(notStored).mockRejectedValueOnce(notStored).mockResolvedValue(undefined);
    const sleep = vi.fn().mockResolvedValue(undefined);
    await submitWithStoreRetry(attempt, { delaysMs: [1, 2, 3], sleep });
    expect(attempt).toHaveBeenCalledTimes(3);
    expect(sleep).toHaveBeenCalledTimes(2);
  });
  it('throws other errors at once and the link error after the last retry', async () => {
    const boom = new Error('Not permitted');
    const a = vi.fn().mockRejectedValue(boom);
    await expect(submitWithStoreRetry(a, { sleep: async () => {} })).rejects.toBe(boom);
    expect(a).toHaveBeenCalledTimes(1);
    const b = vi.fn().mockRejectedValue(notStored);
    await expect(submitWithStoreRetry(b, { delaysMs: [1], sleep: async () => {} })).rejects.toBe(notStored);
    expect(b).toHaveBeenCalledTimes(2);
  });
});
