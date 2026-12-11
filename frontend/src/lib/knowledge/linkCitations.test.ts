import { describe, expect, it } from 'vitest';
import { citedNumbers, linkCitations } from './linkCitations';

describe('linkCitations', () => {
  it('links known numbers only', () => {
    expect(linkCitations('Refund in 30 days [1]. Else [2] or [9].', [1, 2])).toBe('Refund in 30 days.\u2060[1](#huf-cite-1) Else\u2060[2](#huf-cite-2) or [9].');
  });
  it('leaves code, links and array syntax alone', () => {
    const t = 'use `a[1]` and [1](http://x) and\n```\nb[1]\n```';
    expect(linkCitations(t, [1])).toBe(t);
  });
  it('does nothing without citations', () => expect(linkCitations('x [1]', [])).toBe('x [1]'));
  it('lists cited numbers once, in order', () => expect(citedNumbers('a [2] b [1] c [2] [7]', [1, 2])).toEqual([2, 1]));
  it('does not count markers inside code', () => expect(citedNumbers('use `a[2]` then\n```\nb[1]\n```\nsee [2]', [1, 2])).toEqual([2]));
});

describe('linkCitations cleanup', () => {
  it('closes the gap between a pill and the punctuation after it', () => {
    expect(linkCitations('Price is 5 [1] .', [1])).toBe('Price is 5.\u2060[1](#huf-cite-1)');
  });
  it('keeps the period before the marker and joins the marker to the last word', () => {
    expect(linkCitations('See the policy [1][2].', [1, 2])).toBe('See the policy.\u2060[1](#huf-cite-1)[2](#huf-cite-2)');
    expect(linkCitations('See policy [1] now', [1])).toBe('See policy\u2060[1](#huf-cite-1) now');
  });
});

describe('linkCitations marker on its own line', () => {
  it('moves a marker after a paragraph break back onto the sentence', () => {
    expect(linkCitations('Refund in 30 days.\n\n[1]', [1])).toBe('Refund in 30 days.⁠[1](#huf-cite-1)');
    expect(linkCitations('Refund in 30 days.\n[1]\n\nNext paragraph.', [1])).toBe('Refund in 30 days.⁠[1](#huf-cite-1)\n\nNext paragraph.');
  });
  it('does not pull a marker out of a code fence', () => {
    const t = '```\ncode\n```\n[1]';
    expect(linkCitations(t, [1])).toContain('```\n');
  });
});
