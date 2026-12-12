import { describe, expect, it } from 'vitest';
import { citedSet, hasSourcesTail, linkFilenameCitations, splitCited, stripSourcesTail } from './citedState';
import { parseCitations } from './citations';

const c = (n: number, extra = {}) => ({ n, source: 'S', title: `doc-${n}.pdf`, ref: null, score: 0.5, snippet: '', ...extra });

describe('citedState', () => {
  it('uses the server cited flag when present', () => {
    expect([...citedSet([c(1, { cited: true }), c(2, { cited: false })], 'see [2]')]).toEqual([1]);
  });
  it('falls back to markers when cited is absent', () => {
    expect([...citedSet([c(1), c(2)], 'see [2]')]).toEqual([2]);
  });
  it('orders cited first', () => {
    const r = splitCited([c(1), c(2), c(3)], 'x [3]');
    expect(r.cited.map((x) => x.n)).toEqual([3]);
    expect(r.rest.map((x) => x.n)).toEqual([1, 2]);
  });
  it('parses cited and cited_via from the stored JSON (reload parity)', () => {
    const [a] = parseCitations(JSON.stringify([{ n: 1, cited: true, cited_via: 'filename' }]));
    expect(a.cited).toBe(true);
    expect(a.cited_via).toBe('filename');
    expect(parseCitations([{ n: 1 }])[0].cited).toBeUndefined();
  });
  it('strips a trailing Sources list only', () => {
    expect(stripSourcesTail('Answer [1].\n\nSources:\n1. a.pdf\n2. b.pdf\n')).toBe('Answer [1].');
    expect(stripSourcesTail('Sources: are great.\nMore text')).toBe('Sources: are great.\nMore text');
  });
  it('reads the metadata flag', () => {
    expect(hasSourcesTail({ answer_sources_tail: true })).toBe(true);
    expect(hasSourcesTail('{"answer_sources_tail":true}')).toBe(true);
    expect(hasSourcesTail(undefined)).toBe(false);
    expect(hasSourcesTail('bad')).toBe(false);
  });
  it('links filename mentions to pills', () => {
    const cs = [c(1, { cited: true, cited_via: 'filename' }), c(2, { cited: true, cited_via: 'marker' })];
    expect(linkFilenameCitations('See doc-1.pdf and doc-2.pdf.', cs)).toBe('See doc-1.pdf [1](#huf-cite-1) and doc-2.pdf.');
  });
});
