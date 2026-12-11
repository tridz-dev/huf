// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';
import { EvalRunReport } from '../EvalRunReport';
import { displayLabel, ABSTAIN_LABEL } from '../evalFormat';
import { metricsFixture, runFixture } from './fixtures';

afterEach(cleanup);

// Six judge cases: 2 right, 2 undecided (p = 0.5), 2 wrong. 4 decided: accuracy on answered 2/4.
const metrics = metricsFixture(2 / 6, {
  n_cases: 6,
  n_answered: 4,
  n_abstained: 2,
  n_errored: 0,
  abstain_rate: 2 / 6,
  n_correct: 2,
  per_question: {
    urgent: {
      type: 'judge',
      n: 6,
      n_answered: 4,
      n_unanswered: 2,
      n_errored: 0,
      calibration: { bins: [{ lo: 0.7, hi: 0.8, count: 4, mean_conf: 0.8, accuracy: 0.5 }], ece: 0.35, brier: 0.295, n_points: 4, n_cases: 4, n_undecided_excluded: 2 },
      n_correct: 2,
      n_undecided: 2,
      n_decided: 4,
      accuracy: 2 / 6,
      answered_accuracy: 0.5,
      answered_rate: 4 / 6,
      undecided_rate: 2 / 6,
      confusion: {
        true: { true: 1, false: 1, [ABSTAIN_LABEL]: 1 },
        false: { false: 1, true: 1, [ABSTAIN_LABEL]: 1 },
      },
      per_label: {
        true: { precision: 0.5, recall: 1 / 3, f1: 0.4, support: 3 },
        false: { precision: 0.5, recall: 1 / 3, f1: 0.4, support: 3 },
      },
    },
  },
  calibration: { bins: [{ lo: 0.7, hi: 0.8, count: 4, mean_conf: 0.8, accuracy: 0.5 }], ece: 0.35, brier: 0.295, n_points: 4, n_cases: 4, n_undecided_excluded: 2 },
});

function renderRun() {
  const run = runFixture({
    deployments: ['d'],
    metrics: { deployments: ['d'], by_deployment: { d: metrics } },
    cases: [{ state: {}, expected: { urgent: 'yes' }, candidates: null, tags: '', weight: 1 }],
    results: [
      {
        case_idx: 0,
        deployment: 'd',
        outcome: 'answered',
        correct: false,
        failure_kind: 'undecided',
        score: 0,
        latency_ms: 5,
        cost: 0,
        decision_call: 'DC-1',
        error_code: null,
        answer: { urgent: { value: 0.5, confidence: 1 } },
        per_question: { urgent: { kind: 'judge', expected: 'yes', actual: null, confidence: null, correct: false, abs_err: null, abstained: true } },
      },
    ],
  });
  return render(
    <MemoryRouter>
      <EvalRunReport run={run} />
    </MemoryRouter>
  );
}

describe('eval abstention', () => {
  it('labels the abstain column Undecided', () => {
    expect(displayLabel(ABSTAIN_LABEL)).toBe('Undecided');
  });

  it('shows undecided as its own matrix column, never under true', () => {
    renderRun();
    const matrix = screen.getByLabelText('Confusion matrix');
    expect(within(matrix).getByRole('columnheader', { name: 'Undecided' })).toBeTruthy();
    expect(screen.getByTestId(`cm-true-${ABSTAIN_LABEL}`).textContent).toBe('1');
    expect(screen.getByTestId('cm-true-true').textContent).toBe('1');
  });

  it('reports accuracy on answered, answered rate and the undecided count next to accuracy', () => {
    renderRun();
    expect(screen.getByTestId('answered-accuracy').textContent).toBe('50.0%');
    expect(screen.getByTestId('answered-rate').textContent).toBe('66.7%');
    expect(screen.getByTestId('undecided-count').textContent).toBe('2');
  });

  it('failures table reads the answer through the shared presenter with probability and confidence', () => {
    renderRun();
    const row = screen.getByTestId('failure-0:d');
    expect(row.textContent).toContain('Undecided (50% likely yes, 100% confident)');
    expect(within(row).getByText('Undecided', { selector: 'span,div' })).toBeTruthy();
  });

  it('says undecided answers are left out of calibration', () => {
    renderRun();
    expect(screen.getByText(/undecided left out/)).toBeTruthy();
  });
});
