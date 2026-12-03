/** Per-source score scale helpers for the playground (contract C-1; every field may be absent). */
import type { PlaygroundResponse, SearchMode } from '@/services/knowledge/insightsApi';

export type ScoreKind = 'rank_fusion' | 'distance_inverse' | 'bm25' | 'cosine';

export interface SourceMeta {
  kind: ScoreKind | null;
  suggestedMin: number | null;
  supportedModes: SearchMode[] | null;
}

// An earlier backend draft used these names; map them rather than ignore the data.
const KIND_ALIAS: Record<string, ScoreKind> = { rrf: 'rank_fusion', inverse_l2: 'distance_inverse' };
const KINDS: ScoreKind[] = ['rank_fusion', 'distance_inverse', 'bm25', 'cosine'];

function asKind(v: unknown): ScoreKind | null {
  if (typeof v !== 'string') return null;
  const k = KIND_ALIAS[v] ?? v;
  return (KINDS as string[]).includes(k) ? (k as ScoreKind) : null;
}

/** Reads score_kind / suggested_min_score / supported_modes for one source; null fields when the backend does not send them. */
export function sourceMeta(run: PlaygroundResponse | null, source: string): SourceMeta {
  const stat = run?.stats.per_source.find((s) => s.source === source) as (Record<string, unknown> | undefined);
  const scale = (run as unknown as { score_scales?: Record<string, Record<string, unknown>> } | null)?.score_scales?.[source];
  const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null);
  const modes = stat?.supported_modes ?? scale?.supported_modes;
  return {
    kind: asKind(stat?.score_kind ?? scale?.kind),
    suggestedMin: num(stat?.suggested_min_score ?? scale?.suggested_min_score ?? scale?.suggested_min),
    supportedModes: Array.isArray(modes) && modes.length ? (modes as SearchMode[]) : null,
  };
}

export interface SliderScale { max: number; step: number; decimals: number }

/** Slider range for the min-score control. Without a kind, keeps the old behaviour (0..1 by 0.05, or 0.5 steps for open-ended scores). */
export function sliderScale(kind: ScoreKind | null, scoreMax: number): SliderScale {
  if (kind === 'rank_fusion') return { max: 0.05, step: 0.005, decimals: 3 };
  if (kind === 'bm25') return { max: Math.max(scoreMax, 1), step: 0.5, decimals: 1 };
  if (kind === 'cosine' || kind === 'distance_inverse') return { max: 1, step: 0.05, decimals: 2 };
  return scoreMax > 1 ? { max: scoreMax, step: 0.5, decimals: 1 } : { max: 1, step: 0.05, decimals: 2 };
}

/** A shown score must not round across a threshold: below 1 show three decimals (0.5973 reads 0.597, not 0.60). */
export function fmtScore(score: number): string {
  return Math.abs(score) < 1 ? score.toFixed(3) : score.toFixed(2);
}

/** Threshold text: two decimals when that is exact, else three. */
export function fmtThreshold(v: number): string {
  return Math.abs(v * 100 - Math.round(v * 100)) < 1e-9 ? v.toFixed(2) : v.toFixed(3);
}
