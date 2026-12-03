import { describe, expect, it } from 'vitest';
import { executionProfileSchema } from './executionProfileSchema';

describe('executionProfileSchema', () => {
  it('defaults a missing wall time limit to 30', () => {
    const r = executionProfileSchema.parse({ profile_name: 'p' });
    expect(r.max_wall_time_s).toBe(30);
  });

  it("coerces '5' to 5", () => {
    const r = executionProfileSchema.parse({ profile_name: 'p', max_wall_time_s: '5' });
    expect(r.max_wall_time_s).toBe(5);
  });

  it("fails the minimum for ''", () => {
    const r = executionProfileSchema.safeParse({ profile_name: 'p', max_wall_time_s: '' });
    expect(r.success).toBe(false);
    if (!r.success) {
      expect(r.error.issues[0].message).toBe('Wall time limit must be at least 1s');
    }
  });
});
