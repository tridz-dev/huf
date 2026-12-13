import { describe, expect, it } from 'vitest';
import { clearDraft, draftKey, loadDraft, saveDraft } from './draftStore';

const mem = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k), m };
};

describe('draftStore (V1-11)', () => {
  it('keys existing chats by id and new chats by agent', () => {
    expect(draftKey('abc', 'A')).not.toBe(draftKey('abd', 'A'));
    expect(draftKey(null, 'A')).not.toBe(draftKey(null, 'B'));
    expect(draftKey('abc', 'A')).toBe(draftKey('abc', 'B'));
  });
  it('keeps a draft per key and restores it', () => {
    const s = mem();
    saveDraft('c:1', 'hello', s);
    saveDraft('n:A', 'other', s);
    expect(loadDraft('c:1', s)).toBe('hello');
    expect(loadDraft('n:A', s)).toBe('other');
    expect(loadDraft('c:2', s)).toBe('');
  });
  it('clears on empty text or clearDraft', () => {
    const s = mem();
    saveDraft('c:1', 'x', s);
    saveDraft('c:1', '  ', s);
    expect(s.m.size).toBe(0);
    saveDraft('c:1', 'x', s);
    clearDraft('c:1', s);
    expect(loadDraft('c:1', s)).toBe('');
  });
  it('survives a throwing or missing store', () => {
    const bad = { getItem: () => { throw new Error('x'); }, setItem: () => { throw new Error('x'); }, removeItem: () => { throw new Error('x'); } };
    expect(() => saveDraft('k', 'a', bad)).not.toThrow();
    expect(loadDraft('k', bad)).toBe('');
    expect(loadDraft('k', null)).toBe('');
  });
});
