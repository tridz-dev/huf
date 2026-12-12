import { vi } from 'vitest';
vi.mock('@/lib/frappe-sdk', () => ({ call: { post: vi.fn(), get: vi.fn() }, db: {}, auth: {}, frappe: {} }));
import { describe, expect, it } from 'vitest';
import { isStoppedByUser } from './ChatErrorCard';

describe('isStoppedByUser', () => {
  it('treats the cancel marker as a neutral stop, not a failure', () => {
    expect(isStoppedByUser('Cancelled by user')).toBe(true);
    expect(isStoppedByUser('OpenAI is rate-limiting requests')).toBe(false);
    expect(isStoppedByUser(undefined)).toBe(false);
  });
});
