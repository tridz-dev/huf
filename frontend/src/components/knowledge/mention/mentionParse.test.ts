import { describe, expect, it } from 'vitest';
import { detectMention, filterSources, insertMention, mentionedSources, unlinkedMentions } from './mentionParse';

describe('mentionParse', () => {
  it('detects a # at a word start with the typed query', () => {
    expect(detectMention('what is #Ref', 12)).toEqual({ start: 8, query: 'Ref' });
    expect(detectMention('#', 1)).toEqual({ start: 0, query: '' });
  });
  it('ignores # inside words, after a space-ful query, or inside a finished token', () => {
    expect(detectMention('issue#12', 8)).toBeNull();
    expect(detectMention('#Refund policy', 14)).toBeNull();
    expect(detectMention('see #[Refund Policy] now', 24)).toBeNull();
  });
  it('inserts the bracketed token and moves the caret after it', () => {
    const out = insertMention('what is #Ref', 12, { start: 8, query: 'Ref' }, 'Refund Policy 2026');
    expect(out.value).toBe('what is #[Refund Policy 2026] ');
    expect(out.caret).toBe(out.value.length);
  });
  it('lists the mentioned sources, once each', () => {
    expect(mentionedSources('a #[A] b #[B] #[A]')).toEqual(['A', 'B']);
  });
  it('filters by name', () => {
    expect(filterSources([{ name: 'Help Center' }, { name: 'Refund Policy' }], 'ref')).toEqual([{ name: 'Refund Policy' }]);
  });
});


describe('unlinkedMentions', () => {
  it('lists mentioned sources the agent is not linked to', () => {
    expect(unlinkedMentions('see #[A] and #[B]', [{ name: 'A' }])).toEqual(['B']);
    expect(unlinkedMentions('no mention', [{ name: 'A' }])).toEqual([]);
  });
});
