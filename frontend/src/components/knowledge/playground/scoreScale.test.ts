import { describe, expect, it } from 'vitest';
import type { PlaygroundResponse } from '@/services/knowledge/insightsApi';
import { fmtScore, fmtThreshold, sliderScale, sourceMeta } from './scoreScale';

const run = (per: Record<string, unknown>): PlaygroundResponse =>
  ({ results: [], excluded: [], diagnostics: [], stats: { per_source: [{ source: 'KS', ...per }] }, modes: {}, token_preview: null }) as unknown as PlaygroundResponse;

describe('scoreScale', () => {
  it('rank_fusion gets 0.005 steps over a 0.05 range', () => {
    expect(sliderScale('rank_fusion', 0.033)).toEqual({ max: 0.05, step: 0.005, decimals: 3 });
  });
  it('falls back to the old behaviour when the kind is absent', () => {
    expect(sliderScale(null, 1)).toEqual({ max: 1, step: 0.05, decimals: 2 });
    expect(sliderScale(null, 8)).toEqual({ max: 8, step: 0.5, decimals: 1 });
  });
  it('reads meta defensively', () => {
    expect(sourceMeta(null, 'KS')).toEqual({ kind: null, suggestedMin: null, supportedModes: null });
    expect(sourceMeta(run({ score_kind: 'rank_fusion', suggested_min_score: 0.02, supported_modes: ['hybrid'] }), 'KS'))
      .toEqual({ kind: 'rank_fusion', suggestedMin: 0.02, supportedModes: ['hybrid'] });
    expect(sourceMeta(run({ score_kind: 'bogus', suggested_min_score: 'x' }), 'KS').kind).toBeNull();
  });
  it('shows enough decimals that 0.5973 does not read as 0.60', () => {
    expect(fmtScore(0.5973)).toBe('0.597');
    expect(fmtScore(8.281)).toBe('8.28');
    expect(fmtThreshold(0.6)).toBe('0.60');
    expect(fmtThreshold(0.025)).toBe('0.025');
  });
});
