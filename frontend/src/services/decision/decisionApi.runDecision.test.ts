import { beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.hoisted(() => vi.fn());
vi.mock('@/lib/frappe-sdk', () => ({ call: { post, get: vi.fn() } }));
vi.mock('@/lib/frappe-error', () => ({ handleFrappeError: vi.fn() }));

import { runDecision } from './decisionApi';

describe('runDecision candidate provenance', () => {
  beforeEach(() => post.mockReset().mockResolvedValue({ message: { status: 'success' } }));

  it('draws select options from the policy when no candidates are sent', async () => {
    await runDecision({ policy: 'p', state: '{}' });
    expect(post.mock.calls[0][1].candidate_source).toBe('policy_options');
  });

  it('leaves the source to the caller when candidates are supplied', async () => {
    await runDecision({ policy: 'p', state: '{}', candidates: [{ id: 'a', description: '' }] });
    expect(post.mock.calls[0][1].candidate_source).toBeUndefined();
  });
});
