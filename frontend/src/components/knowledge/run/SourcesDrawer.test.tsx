// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SourcesDrawer } from './SourcesDrawer';

const cite = (n: number, score: number) => ({ n, source: 'S', title: `doc-${n}`, ref: null, score, snippet: 'text' });

describe('SourcesDrawer score label', () => {
  it('uses one score format for similarity and keyword scores', () => {
    render(<SourcesDrawer open onOpenChange={() => {}} citations={[cite(1, 0.43), cite(2, 6.37)]} />);
    expect(screen.getByText('Score 0.43')).toBeInTheDocument();
    expect(screen.getByText('Score 6.37')).toBeInTheDocument();
    expect(screen.queryByText(/Match/)).toBeNull();
  });
});
