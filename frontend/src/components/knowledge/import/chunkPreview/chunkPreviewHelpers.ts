import type { ChunkPreview } from '@/services/knowledge/previewApi';

export interface PreviewItem {
  id: string;
  label: string;
  /** Name of an uploaded File record. */
  file?: string;
  text?: string;
  url?: string;
}

export type PreviewState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; data: ChunkPreview };

export const SIZE_MIN = 100;
export const OVERLAP_MIN = 10;
export const SIZE_MAX = 2048;
export const SIZE_STEP = 10;

/** Overlap can never reach half the chunk size (the server clamps the same way). */
export function maxOverlap(size: number): number {
  return Math.floor(size / 2);
}

export function clampOverlap(size: number, overlap: number): number {
  return Math.min(Math.max(overlap, OVERLAP_MIN), maxOverlap(size));
}

export function isEmptyResult(s: PreviewState | undefined): boolean {
  return s?.status === 'ready' && s.data.no_text;
}

export interface PreviewSummary {
  files: number;
  indexable: number;
  noText: number;
  failed: number;
  loading: number;
  chunks: number;
  /** Rough embedding cost: tokens in the shown chunks, scaled to the full chunk count. */
  estTokens: number;
}

export function summarize(items: PreviewItem[], states: Record<string, PreviewState | undefined>): PreviewSummary {
  const out: PreviewSummary = { files: items.length, indexable: 0, noText: 0, failed: 0, loading: 0, chunks: 0, estTokens: 0 };
  for (const item of items) {
    const s = states[item.id];
    if (!s || s.status === 'loading') out.loading += 1;
    else if (s.status === 'error') out.failed += 1;
    else if (s.data.no_text) out.noText += 1;
    else {
      out.indexable += 1;
      out.chunks += s.data.total_chunks;
      out.estTokens += estimateTokens(s.data);
    }
  }
  return out;
}

export function estimateTokens(d: ChunkPreview): number {
  if (d.total_tokens != null) return d.total_tokens;
  const shown = d.chunks.reduce((n, c) => n + c.tokens, 0);
  return d.chunks.length === 0 ? 0 : Math.round((shown / d.chunks.length) * d.total_chunks);
}

export function averageTokens(d: ChunkPreview): number {
  const shown = d.chunks.reduce((n, c) => n + c.tokens, 0);
  return d.chunks.length === 0 ? 0 : Math.round(shown / d.chunks.length);
}

export function formatTokens(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** One line under the footer: what Index will actually do. */
export function footerNote(s: PreviewSummary): string {
  if (s.loading > 0) return 'Splitting…';
  const parts = [`${plural(s.indexable, 'item')} ready`];
  if (s.noText > 0) parts.push(`${s.noText} with no text`);
  if (s.failed > 0) parts.push(`${s.failed} could not be read`);
  return parts.join(', ');
}
