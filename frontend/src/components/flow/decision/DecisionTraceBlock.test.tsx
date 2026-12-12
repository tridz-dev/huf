// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { DecisionTraceBlock } from './DecisionTraceBlock';

const output = (extra: object = {}) => ({
  decision_trace: {
    policy: 'qa-urgency',
    outcome: 'answered',
    answers: [{ question: 'urgent', value: 0.5, confidence: 1 }],
    next_node_id: null,
    reason: 'decision_selected',
    latency_ms: 0.408706022,
    error_code: null,
    ...extra,
  },
});

it('reads a judge answer like the Playground and call detail, and never shows raw reason codes', () => {
  render(<DecisionTraceBlock output={output()} />);
  expect(screen.getByTestId('flow-run-decision-answer-urgent').textContent).toBe(
    'urgent: Undecided (50% likely yes, 100% confident)',
  );
  expect(screen.getByTestId('flow-run-decision-reason').textContent).toBe('Why: The policy picked the path.');
  expect(screen.getByText('0.4 ms')).toBeTruthy();
  expect(document.body.textContent).not.toContain('decision_selected');
});

it('says confidence was not reported when the backend gave none', () => {
  render(<DecisionTraceBlock output={output({ answers: [{ question: 'team', value: 'billing', confidence: null }] })} />);
  expect(screen.getByTestId('flow-run-decision-answer-team').textContent).toBe('team: billing (confidence not reported)');
});
