import { describe, expect, it } from 'vitest';
import { parseSkipped, citationLabel, groupBySource, parseCitations, parseSourcesUsed } from './citations';

describe('citations', () => {
  it('parses JSON strings and tolerates garbage', () => {
    expect(parseCitations('not json')).toEqual([]);
    expect(parseCitations(null)).toEqual([]);
    const out = parseCitations(JSON.stringify([{ n: 2, source: 'Docs', title: 'A', snippet: 'x', score: 0.5 }]));
    expect(out[0]).toMatchObject({ n: 2, source: 'Docs', ref: null });
  });
  it('groups by source in first-seen order', () => {
    const g = groupBySource(parseCitations([{ source: 'B' }, { source: 'A' }, { source: 'B' }]));
    expect(g.map((x) => [x.source, x.citations.length])).toEqual([['B', 2], ['A', 1]]);
  });
  it('citationLabel does not crash on non-URL sources', () => {
    expect(citationLabel('Product Docs')).toBe('Product Docs');
    expect(citationLabel('https://example.com/a')).toBe('example.com');
    expect(citationLabel('')).toBe('unknown');
  });
  it('parseSourcesUsed accepts strings and objects', () => {
    expect(parseSourcesUsed('["A",{"name":"B"}]')).toEqual(['A', 'B']);
  });
  it('parseSkipped reads reason lines', () => {
    expect(parseSkipped('[{"source":"A","reason":"Search failed"}]')).toEqual([{ source: 'A', reason: 'Search failed' }]);
    expect(parseSkipped('x')).toEqual([]);
  });
});
