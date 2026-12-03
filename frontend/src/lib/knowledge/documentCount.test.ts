import { describe, expect, it } from 'vitest';
import { documentCountLabel } from './documentCount';

describe('documentCountLabel', () => {
  it('shows ready and skipped separately', () => {
    expect(documentCountLabel({ total: 12, ready: 10, skipped: 2 })).toBe('10 ready · 2 skipped');
  });
  it('omits skipped when there are none and reads indexed counts the same way', () => {
    expect(documentCountLabel({ total: 1000, indexed: 1000, skipped: 0 })).toBe('1,000 ready');
  });
  it('never counts skipped files as ready', () => {
    expect(documentCountLabel({ total: 5, indexed: 3, skipped: 2 })).toBe('3 ready · 2 skipped');
  });
});
