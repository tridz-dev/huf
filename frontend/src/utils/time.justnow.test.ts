import { describe, expect, it } from 'vitest';
import { formatTimeAgo } from './time';

describe('formatTimeAgo', () => {
  it('uses sentence-case wording inside a sentence', () => {
    expect(formatTimeAgo(new Date().toISOString())).toBe('just now');
  });
});
