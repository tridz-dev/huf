// @vitest-environment jsdom
import { act, render, renderHook, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { KnowledgeSourceDoc } from '@/types/knowledge.types';
import { playgroundSearch, type PlaygroundResponse } from '@/services/knowledge/insightsApi';
vi.mock('@/services/knowledge/insightsApi', () => ({ playgroundSearch: vi.fn() }));
import { SourceAskResults, useSourceAsk } from './SourceAskResults';

const base = { asked: 'refund policy', searching: false, error: null, onClear: vi.fn(), onOpenDocument: vi.fn() };

describe('SourceAskResults', () => {
  it('renders result cards with marked terms', () => {
    const results = [
      { chunk_id: 'a', input_title: 'Policy.pdf', text: 'Our refund policy is simple.', score: 0.9, metadata: { page: 2 } },
      { chunk_id: 'b', title: 'FAQ', text: 'Other text', score: 0.2 },
    ];
    const { container } = render(<SourceAskResults {...base} results={results} />);
    expect(screen.getAllByTestId('result-card')).toHaveLength(2);
    expect(container.querySelectorAll('mark').length).toBeGreaterThan(0);
    expect(screen.getByText('These are the passages your agents would read.')).toBeTruthy();
    expect(screen.getByText('page 2')).toBeTruthy();
  });
  it('shows the empty state', () => {
    render(<SourceAskResults {...base} results={[]} />);
    expect(screen.getByText('Nothing matched. Try different words.')).toBeTruthy();
  });
  it('shows an error', () => {
    render(<SourceAskResults {...base} results={null} error="Boom" />);
    expect(screen.getByText('Boom')).toBeTruthy();
  });
});


describe('useSourceAsk', () => {
  const source = { name: 'source', status: 'Error' } as KnowledgeSourceDoc;

  const response = (skipped: string | null): PlaygroundResponse => ({
    results: [],
    excluded: [],
    diagnostics: [],
    stats: {
      per_source: [{ source: 'source', skipped, hits: skipped ? 0 : 1, latency_ms: 0, mode_applied: null, mode_note: null }],
      latency_ms: 0,
      dropped_by_min_score: 0,
      dropped_by_filter: 0,
      skip_labels: {},
      not_available: '',
    },
    modes: {},
    token_preview: null,
  });

  it('shows indexed passages when the server can search a source with an input error', async () => {
    vi.mocked(playgroundSearch).mockResolvedValueOnce({
      ...response(null),
      results: [{ chunk_id: 'one', source: 'source', text: 'Indexed passage', score: 1 }],
    });
    const { result } = renderHook(() => useSourceAsk(source));

    await act(() => result.current.run('question'));

    expect(result.current.results?.[0].text).toBe('Indexed passage');
    expect(result.current.error).toBeNull();
  });

  it('displays the server diagnostic when the source is skipped', async () => {
    vi.mocked(playgroundSearch).mockResolvedValueOnce({
      ...response('not_ready'),
      diagnostics: [{ source: 'source', status: 'Rebuilding', reason: 'Index is rebuilding.' }],
    });
    const { result } = renderHook(() => useSourceAsk(source));

    await act(() => result.current.run('question'));

    expect(result.current.results).toBeNull();
    expect(result.current.error).toBe('Index is rebuilding.');
  });

  it('prefers the actionable backend error over a generic diagnostic', async () => {
    vi.mocked(playgroundSearch).mockResolvedValueOnce({
      ...response('error'),
      errors: [{ source: 'source', reason: 'Invalid API key or credentials.' }],
      diagnostics: [{ source: 'source', status: 'Error', reason: 'Search failed.' }],
    });
    const { result } = renderHook(() => useSourceAsk(source));

    await act(() => result.current.run('question'));

    expect(result.current.error).toBe('Invalid API key or credentials.');
  });
});
