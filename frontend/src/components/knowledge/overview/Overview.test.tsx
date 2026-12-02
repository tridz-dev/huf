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
});
