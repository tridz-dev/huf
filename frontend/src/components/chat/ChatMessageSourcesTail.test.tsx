// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

const knowledge = {
  citations: [{ n: 3, source: 'S', title: 'doc-3.pdf', ref: null, score: 0.5, snippet: '', cited: true, cited_via: 'filename' }],
  sourcesUsed: ['S'], skipped: [], chunksInjected: 0, response: '',
};
vi.mock('@/lib/knowledge/useRunKnowledge', async (orig) => ({ ...(await orig<object>()), useRunKnowledge: () => ({ data: knowledge, settled: true }) }));
vi.mock('@/components/knowledge/run/SourcesFooter', () => ({ SourcesFooter: () => null }));
vi.mock('@/lib/frappe-sdk', () => ({
  call: { post: vi.fn(), get: vi.fn() },
  db: { getDoc: vi.fn().mockResolvedValue({}), getDocList: vi.fn().mockResolvedValue([]) },
  auth: { getLoggedInUser: vi.fn() },
  frappe: {},
}));

import { ChatMessage } from './ChatMessage';
import type { MessageType } from './types';

afterEach(cleanup);

const TEXT = 'Per doc-3.pdf the answer is 5.\n\nSources:\n1. doc-3.pdf';
const msg = (extra: Partial<MessageType> & { metadata?: unknown }): MessageType =>
  ({ key: 'run-1', from: 'assistant', runStatus: 'Completed', versions: [{ id: 'v1', content: TEXT }], ...extra }) as MessageType;
const tool = { tool_call_id: 't1', name: 'lookup', description: '', status: 'output-available' as const, parameters: {}, result: 'ok', error: undefined };

const show = (m: MessageType, details: boolean) =>
  render(<MemoryRouter><ChatMessage message={m} status="ready" showToolExecutionDetails={details} onFeedback={() => {}} scrollToBottomAfterPaint={() => {}} /></MemoryRouter>);

describe('ChatMessage hides the flagged Sources tail', () => {
  it('in a plain assistant message', () => {
    show(msg({ metadata: { answer_sources_tail: true } }), false);
    expect(screen.queryByText(/Sources:/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Citation 3: doc-3.pdf' })).toBeInTheDocument();
  });
  it('in a message that also carries tool calls', () => {
    show(msg({ metadata: { answer_sources_tail: true }, tools: [tool] }), true);
    expect(screen.getByTestId('live-answer-with-tools')).toBeInTheDocument();
    expect(screen.queryByText(/Sources:/)).toBeNull();
  });
  it('keeps the list when the message is not flagged (both layouts)', () => {
    show(msg({}), false);
    expect(screen.getByText(/Sources:/)).toBeInTheDocument();
    cleanup();
    show(msg({ tools: [tool] }), true);
    expect(screen.getByText(/Sources:/)).toBeInTheDocument();
  });
});
