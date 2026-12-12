// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { distinguishOptions } from './useEmbeddingModels';

const opt = (value: string, label: string) => ({ value, label, provider: 'p' });

describe('distinguishOptions', () => {
  it('adds a suffix from the id when labels collide', () => {
    const out = distinguishOptions([
      opt('gemini-embedding-001', 'Google embeddings'),
      opt('text-embedding-004', 'Google embeddings'),
      opt('text-embedding-3-small', 'OpenAI embeddings'),
      opt('text-embedding-3-large', 'OpenAI embeddings'),
    ]);
    expect(out.map((o) => o.label)).toEqual([
      'Google embeddings (001)',
      'Google embeddings (004)',
      'OpenAI embeddings (3 small)',
      'OpenAI embeddings (3 large)',
    ]);
  });
  it('drops repeated ids and leaves unique labels alone', () => {
    const out = distinguishOptions([opt('a-1', 'A'), opt('a-1', 'A'), opt('b', 'B')]);
    expect(out.map((o) => o.label)).toEqual(['A', 'B']);
  });
});
