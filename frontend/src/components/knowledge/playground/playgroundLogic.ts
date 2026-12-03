/** Pure helpers for the retrieval playground: variant settings, run summary and A vs B. */
import type { PlaygroundChunk, SearchMode } from '@/services/knowledge/insightsApi';

export interface Variant {
  mode: SearchMode | null;
  topK: number;
  minScore: number | null;
}

export const DEFAULT_VARIANT: Variant = { mode: null, topK: 5, minScore: null };
export const MODE_LABEL: Record<SearchMode, string> = { keyword: 'Keyword', vector: 'Vector', hybrid: 'Hybrid' };

/** B starts one notch looser than A: the other mode and a 0.1 lower min score. */
export function variantBFrom(a: Variant): Variant {
  const mode: SearchMode = a.mode === 'vector' ? 'hybrid' : 'vector';
  const minScore = a.minScore == null ? null : Math.max(0, Math.round((a.minScore - 0.1) * 100) / 100);
  return { mode, topK: a.topK, minScore };
}

export function summarizeRun(results: PlaygroundChunk[]): { count: number; avg: number | null } {
  if (!results.length) return { count: 0, avg: null };
  const sum = results.reduce((s, r) => s + r.score, 0);
  return { count: results.length, avg: Math.round((sum / results.length) * 100) / 100 };
}

export function compareRuns(a: PlaygroundChunk[], b: PlaygroundChunk[]) {
  const aIds = new Set(a.map((r) => r.chunk_id));
  const bIds = new Set(b.map((r) => r.chunk_id));
  return {
    shared: b.filter((r) => aIds.has(r.chunk_id)).length,
    onlyA: a.filter((r) => !bIds.has(r.chunk_id)),
    onlyB: b.filter((r) => !aIds.has(r.chunk_id)),
  };
}

export type ScoreLevel = 'good' | 'mid' | 'low';

/** Vector/hybrid scores are 0..1 and read absolutely; keyword scores are open-ended and read relative to the best. */
export function scoreLevel(score: number, all: number[]): ScoreLevel {
  const top = Math.max(0, ...all);
  const v = top > 1 ? (top > 0 ? score / top : 0) : score;
  const [good, mid] = top > 1 ? [0.6, 0.35] : [0.75, 0.5];
  return v >= good ? 'good' : v >= mid ? 'mid' : 'low';
}

/** Open-ended (keyword) scores have no fixed top, so a low one is not a failure: no red. */
export function scorePill(score: number, all: number[]): 'pill-success' | 'pill-warning' | 'pill-danger' | 'pill-neutral' {
  const level = scoreLevel(score, all);
  const openEnded = Math.max(0, ...all) > 1;
  if (score <= 0 || (openEnded && level === 'low')) return 'pill-neutral';
  return LEVEL_PILL[level];
}

/** Index of the first excluded row when scores are ranked best-first (list length when none). -1 without a threshold. */
export function thresholdIndex(scores: number[], minScore: number | null): number {
  if (minScore == null) return -1;
  const i = scores.findIndex((s) => s < minScore);
  return i === -1 ? scores.length : i;
}

export const LEVEL_PILL: Record<ScoreLevel, 'pill-success' | 'pill-warning' | 'pill-danger'> = {
  good: 'pill-success',
  mid: 'pill-warning',
  low: 'pill-danger',
};

/** Longest search text the server accepts (matches the backend limit). */
export const MAX_QUERY_CHARS = 2000;
export const clampQuery = (text: string): string => text.slice(0, MAX_QUERY_CHARS);

/** "1 passage", "3 passages". */
export function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}

/** Shorten text at a word boundary with an ellipsis, never mid-word. */
export function clipAtWord(text: string, limit: number): string {
  const t = text.trim();
  if (t.length <= limit) return t;
  const cut = t.slice(0, limit);
  const space = /\s/.test(t[limit]) ? limit : cut.lastIndexOf(' ');
  return `${(space > limit / 2 ? cut.slice(0, space) : cut).trimEnd()}…`;
}
