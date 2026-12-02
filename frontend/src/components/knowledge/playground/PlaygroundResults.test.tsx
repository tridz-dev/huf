// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { PlaygroundResults } from './PlaygroundResults';
import type { PlaygroundChunk, PlaygroundResponse } from '@/services/knowledge/insightsApi';

const chunk = (id: string, score: number, title = id): PlaygroundChunk => ({ chunk_id: id, score, text: `text ${id}`, source: 'KS', title });
const response = (results: PlaygroundChunk[], excluded: PlaygroundChunk[]): PlaygroundResponse => ({
  results,
  excluded,
  diagnostics: [],
  stats: { latency_ms: 10, per_source: [{ source: 'KS', hits: 3, skipped: null, latency_ms: 10, mode_applied: 'hybrid', mode_note: null }], dropped_by_min_score: excluded.length, dropped_by_filter: 0, skip_labels: {}, not_available: 'Not available for this backend' },
  modes: { KS: ['hybrid'] },
  token_preview: null,
});
const base = { running: false, error: null, mode: 'hybrid', marks: {}, onMark: vi.fn(), showSource: false };

describe('PlaygroundResults', () => {
  it('draws the min-score line between kept and excluded chunks', () => {
    render(<PlaygroundResults {...base} minScore={0.65} run={response([chunk('a', 0.9), chunk('b', 0.7)], [chunk('c', 0.4)])} />);
    expect(screen.getAllByTestId('chunk')).toHaveLength(2);
    expect(screen.getAllByTestId('chunk-excluded')).toHaveLength(1);
    expect(screen.getByTestId('threshold-line')).toHaveTextContent('MIN SCORE 0.65');
    expect(screen.getByText(/1 below threshold/)).toBeInTheDocument();
  });

  it('labels the ordering honestly for one source versus several', () => {
    const { rerender } = render(<PlaygroundResults {...base} minScore={null} run={response([chunk('a', 0.9)], [])} />);
    expect(screen.getByText(/ranked by score/)).toBeInTheDocument();
    rerender(<PlaygroundResults {...base} showSource minScore={null} run={response([chunk('a', 0.9)], [])} />);
    expect(screen.getByText(/ranked across sources/)).toBeInTheDocument();
  });

  it('shows no line without a threshold', () => {
    render(<PlaygroundResults {...base} minScore={null} run={response([chunk('a', 0.9)], [])} />);
    expect(screen.queryByTestId('threshold-line')).toBeNull();
  });

  it('points to diagnostics when nothing came back', () => {
    render(<PlaygroundResults {...base} minScore={null} run={response([], [])} />);
    expect(screen.getByTestId('no-results')).toBeInTheDocument();
  });

  it('shows the error instead of stale results', () => {
    render(<PlaygroundResults {...base} minScore={null} error="boom" run={null} />);
    expect(screen.getByRole('alert')).toHaveTextContent('boom');
  });
});
