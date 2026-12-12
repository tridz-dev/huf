import { describe, expect, it } from 'vitest';
import { formatEmbeddingUsage } from './embeddingUsage';

describe('formatEmbeddingUsage', () => {
  it('is empty when nothing was recorded', () => {
    expect(formatEmbeddingUsage(0, 0)).toBe('');
    expect(formatEmbeddingUsage(undefined, undefined)).toBe('');
  });
  it('shows tokens only when the model has no price data', () => {
    expect(formatEmbeddingUsage(12345, 0)).toBe('12,345 tokens used for indexing');
  });
  it('adds a cost estimate', () => {
    expect(formatEmbeddingUsage(1000000, 0.15)).toBe('1,000,000 tokens used for indexing, about $0.15');
    expect(formatEmbeddingUsage(1000, 0.00002)).toBe('1,000 tokens used for indexing, about $0.0000');
  });
});
