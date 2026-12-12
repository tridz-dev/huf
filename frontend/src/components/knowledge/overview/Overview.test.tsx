// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { CitationsPanel, MissedPanel, RetrievalPanel } from './RetrievalUsage';
import { HealthPanel } from './HealthIngestion';

describe('Overview panels', () => {
  it('says "Not available" for the citations stub instead of 0%', () => {
    render(<CitationsPanel citations={{ available: false, reason: 'Needs the citations contract' }} />);
    expect(screen.getByTestId('not-available')).toHaveTextContent('Not available');
    expect(screen.queryByText('0%')).toBeNull();
  });

  it('shows hit-rate, per-source counts and documents retrieved but never cited', () => {
    render(
      <CitationsPanel
        citations={{
          available: true,
          runs: 3,
          retrieved: 10,
          cited: 4,
          hit_rate: 0.4,
          by_source: [{ source: 'KS A', retrieved: 10, cited: 4, hit_rate: 0.4 }],
          never_cited: [{ source: 'KS A', title: 'old-faq.md', retrieved: 6 }],
        }}
      />,
    );
    expect(screen.getByText('40.0%')).toBeInTheDocument();
    expect(screen.getByTestId('citation-by-source')).toHaveTextContent('4 / 10');
    expect(screen.getByTestId('never-cited')).toHaveTextContent('old-faq.md');
  });

  it('says there is no data, not 0%, when no answer used knowledge', () => {
    render(<CitationsPanel citations={{ available: true, runs: 0, retrieved: 0, cited: 0, hit_rate: null, by_source: [], never_cited: [] }} />);
    expect(screen.getByText(/No answers used knowledge/)).toBeInTheDocument();
  });

  it('shows a reason when retrieval data is unavailable', () => {
    render(<RetrievalPanel retrieval={{ available: false, reason: 'No access' }} />);
    expect(screen.getByTestId('not-available')).toHaveTextContent('No access');
  });

  it('links a missed query into the playground with the query prefilled', () => {
    render(
      <MemoryRouter>
        <MissedPanel missed={{ available: true, rows: [{ query: 'reverse stock entry', source: 'KS 1', count: 14, top_score: 0.31 }] }} />
      </MemoryRouter>,
    );
    expect(screen.getByRole('link', { name: 'Test in playground' })).toHaveAttribute('href', '/knowledge/KS%201/test?q=reverse%20stock%20entry');
    expect(screen.getByText(/14 times/)).toBeInTheDocument();
  });

  it('lists failing sources with a reason line, a pill and Fix', () => {
    render(
      <MemoryRouter>
        <HealthPanel health={{ sources: 3, working: 1, not_working: 1, indexing: 1, paused: 0, problems: [{ source: 'A', label: 'Selling docs', pill: 'Not working', reason: 'Invalid API key' }] }} />
      </MemoryRouter>,
    );
    expect(screen.getByText('Invalid API key')).toBeInTheDocument();
    expect(screen.getByText('Not working')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Fix' })).toHaveAttribute('href', '/knowledge/A');
  });

  const stat = (day: string, score: number | null) => ({ day, searches: 1, avg_top_score: score, zero_result_rate: 0 });
  const retrieval = (series: ReturnType<typeof stat>[]) => ({
    available: true as const,
    low_score_threshold: 0.5,
    current: { searches: 4, avg_top_score: 0.6, zero_result_rate: 0, low_score_rate: 0.25, p95_latency_ms: 1510 },
    prior: { searches: 0, avg_top_score: null, zero_result_rate: null, low_score_rate: null, p95_latency_ms: null },
    series,
  });

  it('uses plain words and hides the trend chart when there are too few days', () => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const { container } = render(<RetrievalPanel retrieval={retrieval([stat('d1', 0.5), stat('d2', 0.7)]) as any} />);
    expect(container.querySelector('svg')).toBeNull();
    expect(screen.getByText('average match score')).toBeInTheDocument();
    expect(screen.getByText('weak matches')).toBeInTheDocument();
    expect(screen.queryByText(/p95/)).toBeNull();
    expect(screen.getByText('no-answer rate')).toBeInTheDocument();
    expect(screen.getByText('Most searches finish within 1,510 ms')).toBeInTheDocument();
    expect(screen.queryByText(/zero-result|95%/)).toBeNull();
  });

  it('draws the trend chart once there are enough days', () => {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const { container } = render(<RetrievalPanel retrieval={retrieval([stat('d1', 0.5), stat('d2', 0.7), stat('d3', 0.6)]) as any} />);
    expect(container.querySelector('svg')).not.toBeNull();
  });
});
