// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { SkippedSourcesNote } from './SkippedSourcesNote';
import { RunKnowledgeCard } from './RunKnowledgeCard';

describe('skipped sources', () => {
  it('notes a skipped source with its reason and a link', () => {
    render(<MemoryRouter><SkippedSourcesNote skipped={[{ source: 'Research Papers', reason: 'search failed' }]} /></MemoryRouter>);
    expect(screen.getByTestId('skipped-sources-note')).toHaveTextContent('Skipped');
    expect(screen.getByText('search failed')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Research Papers' })).toHaveAttribute('href', '/knowledge/Research%20Papers');
  });
  it('renders nothing when none were skipped', () => {
    const { container } = render(<MemoryRouter><SkippedSourcesNote skipped={[]} /></MemoryRouter>);
    expect(container).toBeEmptyDOMElement();
  });
  it('does not count a skipped source as searched in the run card', () => {
    render(
      <MemoryRouter>
        <RunKnowledgeCard knowledge={{ citations: [], sourcesUsed: ['Docs', 'Research Papers'], chunksInjected: 0, skipped: [{ source: 'Research Papers', reason: 'search failed' }] }} />
      </MemoryRouter>,
    );
    expect(screen.getByText('Sources searched').nextSibling).toHaveTextContent('1');
  });
});
