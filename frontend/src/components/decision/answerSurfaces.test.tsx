// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getDecisionCall } from '@/services/decision/decisionApi';
import DecisionCallDetail from '@/pages/decision/DecisionCallDetail';
import { DecisionTraceBlock } from '@/components/flow/decision/DecisionTraceBlock';
import { DecisionResultPanel } from './DecisionResultPanel';

vi.mock('@/services/decision/decisionApi', () => ({ getDecisionCall: vi.fn() }));
vi.mock('@/components/decision/capabilities/useDecisionCapabilities', () => ({
  useDecisionCapabilities: () => ({ canAdmin: false }),
}));
vi.mock('@/components/decision/RuntimeDisabledBanner', () => ({ RuntimeDisabledBanner: () => null }));
vi.mock('@/layouts/PageFrame', () => ({
  PageFrame: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

afterEach(cleanup);

/** One judge answer as the backend reported it, shared by every surface below. */
const stored = (confidence: number | null) => ({ question_id: 'urgent', kind: 'judge', value: 0.5, probabilities: null, confidence });

function renderPanel(confidence: number | null) {
  const result = {
    status: 'success',
    decision_call: null,
    response: {
      status: 'success',
      answers: { urgent: stored(confidence) },
      identity: { provider: '', deployment: '', provider_model_id: '' },
      backend_adapter: 'fake',
      gate_result: 'accepted',
      deployment_fallback_chain: [],
      deployment_fallback_count: 0,
      usage: {},
    },
  } as never;
  render(<DecisionResultPanel running={false} result={result} isAdmin={false} />);
  return document.body.textContent ?? '';
}

async function renderDetail(confidence: number | null) {
  vi.mocked(getDecisionCall).mockResolvedValue({ name: 'call-1', status: 'success', answers: [stored(confidence)], confidence } as never);
  render(
    <MemoryRouter initialEntries={['/executions/decisions/call-1']}>
      <Routes>
        <Route path="/executions/decisions/:name" element={<DecisionCallDetail />} />
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByText('Undecided (50% likely yes)');
  return document.body.textContent ?? '';
}

function renderTrace(confidence: number | null) {
  const output = {
    decision_trace: {
      policy: 'p', outcome: 'answered', next_node_id: null, reason: 'decision_selected', latency_ms: null, error_code: null,
      answers: [{ question: 'urgent', value: 0.5, confidence }],
    },
  };
  render(<DecisionTraceBlock output={output} />);
  return document.body.textContent ?? '';
}

describe('one judge answer reads the same on every surface', () => {
  it.each([
    [1, '100% confident'],
    [null, 'confidence not reported'],
  ])('confidence %s', async (confidence, phrase) => {
    const texts = [renderPanel(confidence)];
    cleanup();
    texts.push(await renderDetail(confidence));
    cleanup();
    texts.push(renderTrace(confidence));
    for (const text of texts) {
      expect(text).toContain('Undecided');
      expect(text).toContain('50% likely yes');
      expect(text).toContain(phrase);
      expect(text).not.toContain('Not recorded for this call');
    }
  });
});
