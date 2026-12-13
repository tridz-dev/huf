import { vi } from 'vitest';
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: {}, auth: {}, frappe: {} }));
import { describe, expect, it } from 'vitest';
import { describeChatError, isStoppedByUser } from './ChatErrorCard';

describe('isStoppedByUser', () => {
  it('treats the cancel marker as a neutral stop, not a failure', () => {
    expect(isStoppedByUser('Cancelled by user')).toBe(true);
    expect(isStoppedByUser('OpenAI is rate-limiting requests')).toBe(false);
    expect(isStoppedByUser(undefined)).toBe(false);
  });
});

describe('describeChatError (V4-12)', () => {
  it('words connection failures as being offline', () => {
    expect(describeChatError('Failed to fetch', true).message).toMatch(/offline/i);
    expect(describeChatError('anything', false).offline).toBe(true);
    expect(describeChatError('NetworkError when attempting to fetch resource.', true).offline).toBe(true);
  });
  it('keeps provider errors as they are', () => {
    expect(describeChatError('OpenAI is rate-limiting requests', true)).toEqual({
      title: 'Agent run failed',
      message: 'OpenAI is rate-limiting requests',
      offline: false,
    });
  });
});
