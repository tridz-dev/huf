import { describe, expect, it } from 'vitest';
import golden from '../../test-fixtures/citation-postcheck-golden.json';
import { normalizeAnswer } from './normalizeAnswer';

interface Case {
  id: string;
  titles: string[];
  answer: string;
  expect: { text: string; cited: number[]; cited_via: string | null; stripped: number[]; mapped: Record<string, number>; dropped_sources: boolean };
}

describe('normalizeAnswer (shared golden cases with postcheck.py)', () => {
  const cases = golden.cases as Case[];
  it('has the full golden set', () => expect(cases.length).toBeGreaterThanOrEqual(20));
  it.each(cases.map((c) => [c.id, c] as const))('%s', (_id, c) => {
    const r = normalizeAnswer(c.answer, c.titles.map((title, i) => ({ n: i + 1, title })));
    const mapped = Object.fromEntries(Object.entries(r.mapped).map(([k, v]) => [k, v]));
    expect({ text: r.text, cited: r.cited, cited_via: r.citedVia, stripped: r.stripped, mapped, dropped_sources: r.droppedSources }).toEqual(c.expect);
  });
});
