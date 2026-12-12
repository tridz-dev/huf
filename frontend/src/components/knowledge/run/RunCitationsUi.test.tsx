// @vitest-environment jsdom
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { SourcesDrawer } from './SourcesDrawer';
import { RunKnowledgeCard } from './RunKnowledgeCard';
import { CitationPill } from './CitationPill';
import { MessageContentWithArtifacts } from '@/components/chat/MessageContentWithArtifacts';

const c = (n: number, extra = {}) => ({ n, source: 'S', title: `doc-${n}.pdf`, ref: null, score: 0.5, snippet: 's', ...extra });
const many = [c(1, { cited: false }), c(2, { cited: true, cited_via: 'marker' }), c(3, { cited: true, cited_via: 'filename' }), c(4, { cited: false })];

describe('SourcesDrawer cited-first', () => {
  it('counts cited, shows cited first and collapses the rest', () => {
    render(<SourcesDrawer open onOpenChange={() => {}} citations={many} />);
    expect(screen.getByText('Sources (2)')).toBeInTheDocument();
    const group = screen.getByTestId('also-retrieved') as HTMLDetailsElement;
    expect(group.open).toBe(false);
    expect(within(group).getByText('Also retrieved (2)')).toBeInTheDocument();
    expect(screen.getAllByTestId('cited-by-filename')).toHaveLength(1);
  });
  it('falls back to markers when cited is absent', () => {
    render(<SourcesDrawer open onOpenChange={() => {}} citations={[c(1), c(2)]} response="yes [2]" />);
    expect(screen.getByText('Sources (1)')).toBeInTheDocument();
  });
});

describe('RunKnowledgeCard', () => {
  const k = { citations: many, sourcesUsed: ['S'], skipped: [], chunksInjected: 0, response: 'nothing' };
  it('uses cited flags, filename note, and a focusable labelled scroller', () => {
    render(<MemoryRouter><RunKnowledgeCard knowledge={k} /></MemoryRouter>);
    expect(screen.getByText('2 of 4')).toBeInTheDocument();
    expect(screen.getByText('cited by file name')).toBeInTheDocument();
    const region = screen.getByRole('region', { name: 'Retrieved passages table' });
    expect(region).toHaveAttribute('tabindex', '0');
  });
});

describe('CitationPill', () => {
  it('is a button with an accessible name', () => {
    render(<MemoryRouter><CitationPill n={1} citation={c(1) as never} /></MemoryRouter>);
    expect(screen.getByRole('button', { name: 'Citation 1: doc-1.pdf' })).toBeInTheDocument();
  });
});

describe('chat rendering', () => {
  it('hides a flagged Sources tail and pills filename citations', () => {
    const text = 'Per doc-3.pdf the answer is 5.\n\nSources:\n1. doc-3.pdf';
    render(<MemoryRouter><MessageContentWithArtifacts content={text} messageId="m" citations={many as never} metadata={{ answer_sources_tail: true }} /></MemoryRouter>);
    expect(screen.queryByText(/Sources:/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Citation 3: doc-3.pdf' })).toBeInTheDocument();
  });
  it('leaves the tail alone without the flag', () => {
    render(<MemoryRouter><MessageContentWithArtifacts content={'A.\n\nSources:\n1. x'} messageId="m" citations={many as never} /></MemoryRouter>);
    expect(screen.getByText(/Sources:/)).toBeInTheDocument();
  });
});
