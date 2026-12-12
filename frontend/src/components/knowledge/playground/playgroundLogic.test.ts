import { describe, expect, it } from 'vitest';
import { scorePill, clipAtWord, plural, compareRuns, scoreLevel, summarizeRun, thresholdIndex, DEFAULT_VARIANT, variantBFrom, clampQuery, MAX_QUERY_CHARS } from './playgroundLogic';
import type { PlaygroundChunk } from '@/services/knowledge/insightsApi';

const chunk = (id: string, score: number): PlaygroundChunk => ({ chunk_id: id, score, text: id, source: 'KS' });

describe('playgroundLogic', () => {
  it('summarizes a run: count and average score', () => {
    expect(summarizeRun([chunk('a', 0.9), chunk('b', 0.7)])).toEqual({ count: 2, avg: 0.8 });
    expect(summarizeRun([])).toEqual({ count: 0, avg: null });
  });

  it('compares run B against A by chunk id', () => {
    const a = [chunk('a', 0.9), chunk('b', 0.8)];
    const b = [chunk('a', 0.88), chunk('c', 0.57), chunk('d', 0.55)];
    const c = compareRuns(a, b);
    expect(c.shared).toBe(1);
    expect(c.onlyB.map((x) => x.score)).toEqual([0.57, 0.55]);
    expect(c.onlyA.map((x) => x.chunk_id)).toEqual(['b']);
  });

  it('classifies scores against the threshold, relative when scores exceed 1', () => {
    expect(scoreLevel(0.91, [0.91, 0.5])).toBe('good');
    expect(scoreLevel(0.6, [0.91, 0.6])).toBe('mid');
    expect(scoreLevel(0.2, [0.91, 0.2])).toBe('low');
    // keyword (open-ended) scores use the share of the best score
    expect(scoreLevel(12, [12, 10, 3])).toBe('good');
    expect(scoreLevel(3, [12, 10, 3])).toBe('low');
  });

  it('finds where the min-score line sits in a score-ordered list', () => {
    expect(thresholdIndex([0.9, 0.7, 0.4], 0.65)).toBe(2);
    expect(thresholdIndex([0.9, 0.7], 0.65)).toBe(2);
    expect(thresholdIndex([0.9, 0.7], null)).toBe(-1);
  });

  it('derives variant B from A with a looser threshold', () => {
    const b = variantBFrom({ ...DEFAULT_VARIANT, mode: 'hybrid', topK: 8, minScore: 0.65 });
    expect(b.mode).toBe('vector');
    expect(b.minScore).toBeCloseTo(0.55);
    expect(b.topK).toBe(8);
  });

  it('clamps search text to the server limit', () => {
    expect(MAX_QUERY_CHARS).toBe(2000);
    expect(clampQuery('x'.repeat(2000))).toHaveLength(2000);
    expect(clampQuery('x'.repeat(2001))).toHaveLength(2000);
    expect(clampQuery('hi')).toBe('hi');
  });
});

describe('plain-language helpers', () => {
  it('pluralises', () => {
    expect(plural(1, 'passage')).toBe('1 passage');
    expect(plural(2, 'passage')).toBe('2 passages');
  });
  it('clips at a word boundary with an ellipsis', () => {
    expect(clipAtWord('one two three four', 10)).toBe('one two…');
    expect(clipAtWord('short', 10)).toBe('short');
  });
});

describe('scorePill', () => {
  it('never shows low or zero keyword scores as red', () => {
    expect(scorePill(3, [12, 10, 3])).toBe('pill-neutral');
    expect(scorePill(0, [12, 0])).toBe('pill-neutral');
    expect(scorePill(0, [0.9, 0])).toBe('pill-neutral');
    expect(scorePill(12, [12, 3])).toBe('pill-success');
    expect(scorePill(0.2, [0.9, 0.2])).toBe('pill-danger');
  });
});

describe('scorePill amber rules', () => {
  it('never uses amber for keyword scores or passages above the minimum', () => {
    expect(scorePill(5, [9, 5, 1])).not.toBe('pill-warning');
    expect(scorePill(0.6, [0.9, 0.6], true)).toBe('pill-neutral');
    expect(scorePill(0.6, [0.9, 0.6], false)).toBe('pill-warning');
  });
});
