import { describe, expect, it } from 'vitest';
import { isPlaceholderTitle, snippetFromText } from './placeholderTitle';

describe('isPlaceholderTitle', () => {
  it('flags server placeholders and empty titles', () => {
    expect(isPlaceholderTitle('Streaming chat with Hub Orchestrator')).toBe(true);
    expect(isPlaceholderTitle('Chat with Sales')).toBe(true);
    expect(isPlaceholderTitle('Untitled Chat')).toBe(true);
    expect(isPlaceholderTitle('')).toBe(true);
    expect(isPlaceholderTitle(undefined)).toBe(true);
  });
  it('keeps real titles', () => {
    expect(isPlaceholderTitle('Quarterly plan')).toBe(false);
  });
});

describe('snippetFromText', () => {
  it('collapses whitespace and markup', () => {
    expect(snippetFromText('  <p>Hello\n  **world**</p> ')).toBe('Hello world');
  });
  it('caps long text with an ellipsis', () => {
    const out = snippetFromText('word '.repeat(40));
    expect(out.length).toBeLessThanOrEqual(48);
    expect(out.endsWith('…')).toBe(true);
  });
  it('returns empty for nothing', () => {
    expect(snippetFromText(null)).toBe('');
  });
});
