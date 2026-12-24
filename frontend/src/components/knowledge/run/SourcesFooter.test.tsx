// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

const knows: { current: { name: string }[] } = { current: [] };
const knowledge: { current: Record<string, unknown> } = { current: {} };
vi.mock('@/lib/knowledge/useRunKnowledge', async (orig) => ({ ...(await orig<object>()), useRunKnowledge: () => ({ data: knowledge.current, settled: true }) }));
vi.mock('@/components/knowledge/mention/useAgentKnows', () => ({ useAgentKnows: () => knows.current }));

import { SourcesFooter } from './SourcesFooter';

const c = (n: number, extra = {}) => ({ n, source: 'S', title: `doc-${n}.pdf`, ref: null, score: 0.5, snippet: 's', ...extra });
const show = () => render(<MemoryRouter><SourcesFooter runId="run-1" /></MemoryRouter>);

describe('SourcesFooter cited count', () => {
  it('counts only cited passages', () => {
    knowledge.current = { citations: [c(1, { cited: true }), c(2, { cited: false }), c(3, { cited: false })], sourcesUsed: ['S'], skipped: [], chunksInjected: 0, response: '' };
    show();
    expect(screen.getByRole('button', { name: /Sources \(1\)/ })).toBeInTheDocument();
  });
  it('says retrieved passages when none were cited', () => {
    knowledge.current = { citations: [c(1, { cited: false }), c(2, { cited: false })], sourcesUsed: ['S'], skipped: [], chunksInjected: 0, response: '' };
    show();
    expect(screen.getByRole('button', { name: 'Retrieved passages (2)' })).toBeInTheDocument();
  });
  it('hands the answer to the drawer for the marker fallback', () => {
    knowledge.current = { citations: [c(1), c(2), c(3)], sourcesUsed: ['S'], skipped: [], chunksInjected: 0, response: 'yes [3]' };
    show();
    fireEvent.click(screen.getByRole('button', { name: /Sources \(1\)/ }));
    expect(screen.getByText('Sources (1)', { selector: 'h2' })).toBeInTheDocument();
  });
});

describe('SourcesFooter without sources', () => {
  const none = { citations: [], sourcesUsed: [], skipped: [], chunksInjected: 0, agent: 'A' };
  it('says so under an answer, but not under a failed run', () => {
    knows.current = [{ name: 'Facts' }];
    knowledge.current = { ...none, failed: false };
    const { unmount } = show();
    expect(screen.getByTestId('no-sources-note')).toBeInTheDocument();
    unmount();
    knowledge.current = { ...none, failed: true };
    show();
    expect(screen.queryByTestId('no-sources-note')).toBeNull();
  });
  it('does not call an error message grounded', () => {
    knowledge.current = { ...none, citations: [c(1)], sourcesUsed: ['S'], failed: true };
    show();
    expect(screen.getByRole('button', { name: 'Retrieved passages (1)' })).toBeInTheDocument();
    expect(screen.queryByTestId('grounded-in')).toBeNull();
  });
});
