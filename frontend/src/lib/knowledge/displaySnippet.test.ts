import { describe, expect, it } from 'vitest';
import { displaySnippet } from './displaySnippet';

describe('displaySnippet', () => {
  it('strips heading, quote, list and emphasis markers', () => {
    expect(displaySnippet('# Returns Policy\nItems can be returned.')).toBe('Returns Policy Items can be returned.');
    expect(displaySnippet('> quoted\n- one\n* two\n1. three\n**Bold start')).toBe('quoted one two three Bold start');
  });
  it('leaves normal text and inner markers alone', () => {
    expect(displaySnippet('Costs 5 * 2 and a #hashtag')).toBe('Costs 5 * 2 and a #hashtag');
    expect(displaySnippet(null)).toBe('');
  });
});
