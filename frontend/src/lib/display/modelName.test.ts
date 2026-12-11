import { describe, expect, it } from 'vitest';
import { friendlyModelName } from './modelName';

describe('friendlyModelName', () => {
  it('humanises chat model ids', () => {
    expect(friendlyModelName('gemini-flash-latest')).toBe('Gemini Flash');
    expect(friendlyModelName('gemini/gemini-2.5-flash')).toBe('Gemini 2.5 Flash');
    expect(friendlyModelName('gpt-4o-mini')).toBe('GPT 4o Mini');
  });
  it('names embedding models by owner', () => {
    expect(friendlyModelName('gemini-embedding-001')).toBe('Google embeddings');
    expect(friendlyModelName('text-embedding-3-small')).toBe('OpenAI embeddings');
  });
  it('prefers the record label', () => {
    expect(friendlyModelName('gemini-flash-latest', 'Fast model')).toBe('Fast model');
  });
  it('handles empty input', () => {
    expect(friendlyModelName(null)).toBe('');
  });
});
