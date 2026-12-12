import { describe, expect, it } from 'vitest';
import { clipAtWord, clipConversationTitle } from './clipTitle';

describe('clipConversationTitle', () => {
  it('leaves short titles alone', () => {
    expect(clipConversationTitle('Care plans', 'recents_list')).toBe('Care plans');
  });
  it('clips at a word boundary with an ellipsis', () => {
    const out = clipConversationTitle('What is the policy for emergency discharge planning', 'recents_list');
    expect(out.endsWith('…')).toBe(true);
    expect(out).toBe('What is the policy for…');
  });
  it('never cuts mid-word when a boundary exists', () => {
    expect(clipAtWord('one two three four', 10)).toBe('one two…');
  });
  it('backs up to a word even when the boundary is early', () => {
    expect(clipAtWord('Hi extraordinarilylongword', 12)).toBe('Hi…');
  });
  it('treats a newline as a boundary', () => {
    expect(clipAtWord('first line\nsecondlinehere', 15)).toBe('first line…');
  });
});
