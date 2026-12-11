// @vitest-environment jsdom
// Mutation-audit backfill (Track-Item: AUDIT-MUT-1): several failed sources, and failures next to results.
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PlaygroundResults } from './PlaygroundResults';
import type { PlaygroundChunk, PlaygroundResponse } from '@/services/knowledge/insightsApi';

const chunk = (id: string, score: number): PlaygroundChunk => ({ chunk_id: id, score, text: `text ${id}`, source: 'KS', title: id });
const run = (results: PlaygroundChunk[], errors: Array<{ source: string; reason: string }>): PlaygroundResponse => ({
  results,
  excluded: [],
  errors,
  diagnostics: [],
  stats: { latency_ms: 10, per_source: [{ source: 'KS', hits: 1, skipped: null, latency_ms: 10, mode_applied: 'hybrid', mode_note: null }], dropped_by_min_score: 0, dropped_by_filter: 0, skip_labels: {}, not_available: 'n/a' },
  modes: { KS: ['hybrid'] },
  token_preview: null,
});
const base = { running: false, error: null, mode: 'hybrid', marks: {}, onMark: vi.fn(), showSource: false, minScore: null };

describe('PlaygroundResults search errors', () => {
  it('names each failed source when more than one failed', () => {
    const errors = [{ source: 'Docs', reason: 'the search store is unreachable' }, { source: 'Wiki', reason: 'the search failed' }];
    render(<PlaygroundResults {...base} run={run([], errors)} />);
    const alerts = screen.getAllByTestId('search-error');
    expect(alerts).toHaveLength(2);
    expect(alerts[0]).toHaveTextContent(/^Docs: This source could not be searched.*the search store is unreachable/);
    expect(alerts[1]).toHaveTextContent(/^Wiki: This source could not be searched.*the search failed/);
  });

  it('does not repeat the source name when a single source failed', () => {
    render(<PlaygroundResults {...base} run={run([], [{ source: 'Docs', reason: 'the search failed' }])} />);
    expect(screen.getByTestId('search-error').textContent).not.toContain('Docs');
  });

  it('is announced as an alert', () => {
    render(<PlaygroundResults {...base} run={run([], [{ source: 'Docs', reason: 'the search failed' }])} />);
    expect(screen.getByRole('alert')).toHaveTextContent('could not be searched');
  });

  it('keeps showing the passages that did come back from the other sources', () => {
    render(<PlaygroundResults {...base} run={run([chunk('a', 0.9)], [{ source: 'Wiki', reason: 'the search failed' }])} />);
    expect(screen.getAllByTestId('chunk')).toHaveLength(1);
    expect(screen.getByTestId('search-error')).toBeInTheDocument();
    expect(screen.queryByTestId('no-results')).toBeNull();
  });
});
