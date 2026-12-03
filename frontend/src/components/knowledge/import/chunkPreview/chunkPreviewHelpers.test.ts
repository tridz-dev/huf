import { describe, expect, it } from 'vitest';
import type { ChunkPreview } from '@/services/knowledge/previewApi';
import { clampOverlap, estimateTokens, footerNote, summarize, type PreviewItem, type PreviewState } from './chunkPreviewHelpers';

const base: ChunkPreview = {
  no_text: false, chunks: [], total_chunks: 0, total_tokens: 0, character_count: 0, chunk_size: 512, chunk_overlap: 50,
  source_chunk_size: 512, source_chunk_overlap: 50, used_ocr: false, ocr_available: false, truncated: false,
};
const ready = (over: Partial<ChunkPreview>): PreviewState => ({ status: 'ready', data: { ...base, ...over } });
const items: PreviewItem[] = [
  { id: 'a', label: 'a.pdf' }, { id: 'b', label: 'b.pdf' }, { id: 'c', label: 'c.md' }, { id: 'd', label: 'd.md' },
];

describe('chunk preview helpers', () => {
  it('clamps overlap to half the chunk size', () => {
    expect(clampOverlap(100, 80)).toBe(50);
    expect(clampOverlap(100, -3)).toBe(10);
  });

  it('summarizes ready, no-text, failed and loading items', () => {
    const s = summarize(items, {
      a: ready({ total_chunks: 14, total_tokens: 2000 }),
      b: ready({ no_text: true }),
      c: { status: 'error', message: 'boom' },
    });
    expect(s).toMatchObject({ indexable: 1, noText: 1, failed: 1, loading: 1, chunks: 14, estTokens: 2000 });
    expect(footerNote(s)).toBe('Splitting…');
  });

  it('describes what Index will do', () => {
    const s = summarize(items.slice(0, 2), { a: ready({ total_chunks: 3, total_tokens: 10 }), b: ready({ no_text: true }) });
    expect(footerNote(s)).toBe('1 item ready, 1 with no text');
  });

  it('scales the token estimate when only some chunks are shown', () => {
    const d = { ...base, total_tokens: null, total_chunks: 100, chunks: [{ index: 0, text: '', tokens: 10, char_start: 0, char_end: 1 }] };
    expect(estimateTokens(d)).toBe(1000);
  });
});
