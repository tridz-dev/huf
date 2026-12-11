// @vitest-environment jsdom
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import type { PlaygroundChunk, PlaygroundResponse } from '@/services/knowledge/insightsApi';
import { DEFAULT_VARIANT } from './playgroundLogic';

const state: { current: Record<string, unknown> } = { current: {} };
vi.mock('./usePlayground', () => ({ usePlayground: () => state.current }));
vi.mock('./PlaygroundRail', () => ({ PlaygroundRail: () => null }));
vi.mock('@/services/knowledgeApi', () => ({ getKnowledgeSources: () => Promise.resolve({ items: [] }) }));

import { KnowledgePlayground } from './KnowledgePlayground';

globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;

const chunk = (id: string, score: number, source = 'KS'): PlaygroundChunk => ({ chunk_id: id, score, text: `text ${id}`, source, title: id });
const run = (results: PlaygroundChunk[], excluded: PlaygroundChunk[], per: Record<string, unknown> = {}): PlaygroundResponse =>
  ({ results, excluded, diagnostics: [], stats: { latency_ms: 1, per_source: [{ source: 'KS', hits: 1, skipped: null, latency_ms: 1, mode_applied: null, mode_note: null, ...per }], dropped_by_min_score: excluded.length, dropped_by_filter: 0, skip_labels: {}, not_available: '' }, modes: { KS: ['hybrid'] }, token_preview: null }) as unknown as PlaygroundResponse;

const base = () => ({
  query: 'q', setQuery: vi.fn(), sources: ['KS'], setSources: vi.fn(), setA: vi.fn(), setB: vi.fn(), setCompare: vi.fn(),
  documentFilter: '', setDocumentFilter: vi.fn(), running: false, error: null, ranAt: 1, marks: {}, mark: vi.fn(), run: vi.fn(), reset: vi.fn(),
  a: { ...DEFAULT_VARIANT, minScore: 0.5 }, b: { mode: 'vector', topK: 5, minScore: 0.3 },
});

const show = () => render(<MemoryRouter><KnowledgePlayground knowledgeSource="KS" sourceLabel="KS" canWrite={false} /></MemoryRouter>);

beforeAll(() => {
  window.matchMedia ??= ((q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, dispatchEvent: () => false, onchange: null })) as unknown as typeof window.matchMedia;
});

describe('KnowledgePlayground compare mode', () => {
  it('shows labelled A and B result lists, each with its own threshold and mode', () => {
    state.current = { ...base(), compare: true, runA: run([chunk('a', 0.9)], [chunk('c', 0.4)]), runB: run([chunk('b', 0.8)], [chunk('d', 0.2)]) };
    show();
    expect(screen.getByText('Variant A')).toBeInTheDocument();
    const b = screen.getByTestId('variant-b-results');
    expect(within(b).getByText('Variant B')).toBeInTheDocument();
    expect(within(b).getByTestId('threshold-line')).toHaveTextContent(/min score 0\.30/i);
    expect(within(b).getByText(/ranked by score/)).toBeInTheDocument();
    expect(within(b).queryByText('text a')).toBeNull();
  });
  it('shows a single unlabelled list without compare', () => {
    state.current = { ...base(), compare: false, runA: run([chunk('a', 0.9)], []), runB: null };
    show();
    expect(screen.getByText('Results')).toBeInTheDocument();
    expect(screen.queryByTestId('variant-b-results')).toBeNull();
  });
  it('hides B while a run is in flight', () => {
    state.current = { ...base(), compare: true, running: true, runA: run([chunk('a', 0.9)], []), runB: run([chunk('b', 0.8)], []) };
    show();
    expect(screen.queryByTestId('variant-b-results')).toBeNull();
  });
  it('offers the suggested minimum per variant, and not for several sources', () => {
    const per = { score_kind: 'rank_fusion', suggested_min_score: 0.02 };
    state.current = { ...base(), compare: true, runA: run([chunk('a', 0.03)], [], per), runB: run([chunk('b', 0.03)], [], { ...per, suggested_min_score: 0.025 }) };
    const { unmount } = show();
    expect(screen.getByTestId('a-suggested-min')).toHaveTextContent('0.02');
    expect(screen.getByTestId('b-suggested-min')).toHaveTextContent('0.025');
    unmount();
    state.current = { ...base(), sources: ['KS', 'KS2'], compare: true, runA: run([chunk('a', 0.03)], [], per), runB: run([chunk('b', 0.03)], [], per) };
    show();
    expect(screen.queryByTestId('a-suggested-min')).toBeNull();
    expect(screen.queryByTestId('b-suggested-min')).toBeNull();
  });
});
