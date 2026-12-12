import { describe, expect, it } from 'vitest';
import { isEntryVisible } from './visibleWhen';

describe('isEntryVisible', () => {
  it('reads advanced_config keys (faiss ivf nlist)', () => {
    const entry = { visible_when: { faiss_index_type: 'ivf' } };
    expect(isEntryVisible(entry, { advanced_config: { faiss_index_type: 'ivf' } })).toBe(true);
    expect(isEntryVisible(entry, { advanced_config: { faiss_index_type: 'flat' } })).toBe(false);
  });
  it('reads boolean toggles (weaviate hybrid_alpha)', () => {
    const entry = { visible_when: { hybrid_search: true } };
    expect(isEntryVisible(entry, { advanced_config: { hybrid_search: true } })).toBe(true);
  });
  it('falls back to root form fields', () => {
    expect(isEntryVisible({ visible_when: { knowledge_type: 'Chroma' } }, { knowledge_type: 'Chroma' })).toBe(true);
  });
  it('is visible with no condition', () => {
    expect(isEntryVisible({}, {})).toBe(true);
  });
});
