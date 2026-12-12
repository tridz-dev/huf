// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { DecisionTraceChip, OUTCOME_TONE } from './DecisionTraceChip';
import { renderDecisionResult } from './DecisionToolCard';
import type { DecisionTrace } from '@/types/decision.types';

const base: DecisionTrace = {
  decision_call: 'DC-0001',
  policy: 'route-ticket',
  policy_version: 3,
  surface: 'agent_tool',
  mode: 'enforce',
  outcome: 'answered',
  answers: [{ question: 'q1', value: 'billing', confidence: 0.91 }],
  deployment: 'clef-flash-prod',
  latency_ms: 84,
  cost: 0.00012,
  error_code: null,
};

const renderChip = (trace: DecisionTrace) =>
  render(
    <MemoryRouter>
      <DecisionTraceChip trace={trace} />
    </MemoryRouter>,
  );

afterEach(() => cleanup());

describe('DecisionTraceChip', () => {
  it('renders the sentence Decided · policy · answer with mono latency', () => {
    renderChip(base);
    const chip = screen.getByTestId('decision-trace-chip');
    expect(chip.textContent).toContain('Decided');
    expect(chip.textContent).toContain('route-ticket');
    expect(chip.textContent).toContain('billing');
    expect(chip.textContent).toContain('84 ms');
    expect(screen.getByText('84 ms').className).toContain('font-mono');
  });

  it('links to the decision call record', () => {
    renderChip(base);
    expect(screen.getByTestId('decision-trace-chip').getAttribute('href')).toBe('/executions/decisions/DC-0001');
  });

  it.each([
    ['answered', 'ready', 'billing'],
    ['abstained', 'neutral', 'Abstained'],
    ['blocked', 'attention', 'Blocked'],
    ['error', 'error', 'Error'],
  ] as const)('renders %s with tone %s', (outcome, tone, label) => {
    renderChip({ ...base, outcome, answers: outcome === 'answered' ? base.answers : [] });
    const chip = screen.getByTestId('decision-trace-chip');
    expect(chip.getAttribute('data-outcome')).toBe(outcome);
    expect(chip.textContent).toContain(label);
    expect(OUTCOME_TONE[outcome]).toBe(tone);
    expect(chip.querySelector('[data-tone]')?.getAttribute('data-tone')).toBe(tone);
  });

  it('keeps one line and truncates a long policy name', () => {
    renderChip({ ...base, policy: 'a-very-long-policy-name-that-keeps-going-and-going' });
    const chip = screen.getByTestId('decision-trace-chip');
    expect(chip.className).toContain('whitespace-nowrap');
    expect(chip.querySelector('.truncate')?.textContent).toBe('a-very-long-policy-name-that-keeps-going-and-going');
  });

  it('omits latency when it is not a finite value', () => {
    renderChip({ ...base, latency_ms: Number.NaN });
    expect(screen.getByTestId('decision-trace-chip').querySelector('.font-mono')).toBeNull();
  });
});

describe('renderDecisionResult', () => {
  it('renders the chip from a decide tool result', () => {
    render(
      <MemoryRouter>{renderDecisionResult({ decision_trace: base })}</MemoryRouter>,
    );
    expect(screen.getByTestId('decision-trace-chip')).toBeTruthy();
  });

  it('renders no chip when the result carries no trace', () => {
    expect(renderDecisionResult({ ok: true })).toBeNull();
    expect(renderDecisionResult(JSON.stringify({ decision_trace: { policy: 'x' } }))).toBeNull();
  });
});
