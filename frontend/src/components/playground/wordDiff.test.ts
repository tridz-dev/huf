import { describe, expect, it } from 'vitest';
import { wordDiff, type DiffSegment } from './wordDiff';

const join = (segs: DiffSegment[]) => segs.map((s) => s.text).join('');
const only = (segs: DiffSegment[], type: DiffSegment['type']) =>
  segs.filter((s) => s.type === type).map((s) => s.text);

describe('wordDiff', () => {
  it('identical text is one unchanged segment per side', () => {
    const d = wordDiff('the quick fox', 'the quick fox');
    expect(d.a).toEqual([{ text: 'the quick fox', type: 'unchanged' }]);
    expect(d.b).toEqual(d.a);
  });

  it('both empty yields no segments', () => {
    expect(wordDiff('', '')).toEqual({ a: [], b: [] });
  });

  it('empty vs text marks the whole other side added/removed', () => {
    expect(wordDiff('', 'hello world')).toEqual({ a: [], b: [{ text: 'hello world', type: 'added' }] });
    expect(wordDiff('hello world', '')).toEqual({ a: [{ text: 'hello world', type: 'removed' }], b: [] });
  });

  it('marks a replaced word on both sides and preserves the original text exactly', () => {
    const a = 'the quick  brown fox\n';
    const b = 'the slow  brown fox\n';
    const d = wordDiff(a, b);
    expect(join(d.a)).toBe(a);
    expect(join(d.b)).toBe(b);
    expect(only(d.a, 'removed')).toEqual(['quick']);
    expect(only(d.b, 'added')).toEqual(['slow']);
  });

  it('handles pure insertion and deletion', () => {
    const ins = wordDiff('a c', 'a b c');
    expect(only(ins.b, 'added').join('').trim()).toBe('b');
    expect(only(ins.a, 'removed')).toEqual([]);
    const del = wordDiff('a b c', 'a c');
    expect(only(del.a, 'removed').join('').trim()).toBe('b');
  });

  it('merges adjacent same-type tokens into one segment', () => {
    const d = wordDiff('x one two y', 'x y');
    expect(d.a.filter((s) => s.type === 'removed')).toHaveLength(1);
  });

  it('whitespace-only differences are changes, not ignored', () => {
    const d = wordDiff('a b', 'a  b');
    expect(join(d.a)).toBe('a b');
    expect(join(d.b)).toBe('a  b');
    expect(d.a.some((s) => s.type !== 'unchanged')).toBe(true);
  });

  it('is case sensitive and handles unicode', () => {
    expect(only(wordDiff('Hello', 'hello').a, 'removed')).toEqual(['Hello']);
    const d = wordDiff('héllo 世界', 'héllo 世界!');
    expect(join(d.b)).toBe('héllo 世界!');
  });

  it('degrades to whole-text changed above 1200 tokens per side (silent, documented)', () => {
    const big = Array.from({ length: 1300 }, (_, i) => `w${i}`).join(' ');
    const d = wordDiff(big, big);
    expect(d.a).toEqual([{ text: big, type: 'removed' }]);
    expect(d.b).toEqual([{ text: big, type: 'added' }]);
  });

  it('still diffs at exactly the token limit', () => {
    const n = 600; // 600 words + 599 separators = 1199 tokens
    const text = Array.from({ length: n }, (_, i) => `w${i}`).join(' ');
    expect(wordDiff(text, text).a).toEqual([{ text, type: 'unchanged' }]);
  });

  it('one oversized side triggers the degrade', () => {
    const big = Array.from({ length: 1300 }, (_, i) => `w${i}`).join(' ');
    expect(wordDiff('small', big).a).toEqual([{ text: 'small', type: 'removed' }]);
  });
});
