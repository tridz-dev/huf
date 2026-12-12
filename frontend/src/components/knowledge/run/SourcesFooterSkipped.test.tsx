// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';

const data = {
  citations: [],
  sourcesUsed: ['Store Smart'],
  chunksInjected: 1,
  skipped: [{ source: 'Returns Policy', reason: 'Not ready yet: its index is still building or failed.' }],
  agent: 'A',
  response: 'ok',
};
vi.mock('@/lib/knowledge/useRunKnowledge', async (orig) => ({
  ...(await orig<typeof import('@/lib/knowledge/useRunKnowledge')>()),
  useRunKnowledge: () => ({ data, loading: false, settled: true }),
}));
vi.mock('@/components/knowledge/mention/useAgentKnows', () => ({ useAgentKnows: () => [] }));

import { SourcesFooter } from './SourcesFooter';

describe('SourcesFooter skipped note', () => {
  it('shows the skipped Mandatory source next to the grounded one', () => {
    render(<MemoryRouter><SourcesFooter runId="r1" /></MemoryRouter>);
    expect(screen.getByTestId('grounded-in')).toHaveTextContent('Store Smart');
    expect(screen.getByTestId('skipped-sources-note')).toHaveTextContent('Returns Policy');
    expect(screen.getByTestId('skipped-sources-note')).toHaveTextContent('Not ready yet');
  });
});
