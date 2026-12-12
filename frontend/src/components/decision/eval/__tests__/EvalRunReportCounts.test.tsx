// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';
import { EvalRunReport } from '../EvalRunReport';
import { caseCounts, formatOf, metricBasis } from '../evalFormat';
import { metricsFixture, runFixture } from './fixtures';

afterEach(cleanup);

// Six cases, two correct, one errored, one abstained, weights summing to 7 (hand-computed in the backend tests).
const withCounts = metricsFixture(2 / 7, {
  n_cases: 6,
  n_answered: 4,
  n_abstained: 1,
  n_errored: 1,
  n_correct: 2,
  weight_total: 7,
  accuracy_unweighted: 2 / 6,
  abstain_rate: 1 / 6,
  error_rate: 1 / 6,
  macro_f1: 0.5417,
  per_question: {
    queue: {
      type: 'select',
      n: 6,
      n_answered: 4,
      n_undecided: 1,
      n_errored: 1,
      n_unanswered: 2,
      n_correct: 3,
      accuracy: 0.5,
      macro_f1: 0.5833,
      calibration: { bins: [{ lo: 0.8, hi: 0.9, count: 2, mean_conf: 0.85, accuracy: 0.5 }], ece: 0.1, brier: 0.2, n_points: 7, n_cases: 4 },
      confusion: { a: { a: 1, b: 1, __none__: 1 }, b: { b: 2, __none__: 1 } },
      per_label: {
        a: { precision: 1, recall: 1 / 3, f1: 0.5, support: 3 },
        b: { precision: 2 / 3, recall: 2 / 3, f1: 2 / 3, support: 3 },
      },
    },
  },
  calibration: { bins: [{ lo: 0.8, hi: 0.9, count: 2, mean_conf: 0.85, accuracy: 0.5 }], ece: 0.1, brier: 0.2, n_points: 7, n_cases: 4 },
});

function renderRun(metrics = withCounts) {
  const run = runFixture({ deployments: ['d'], metrics: { deployments: ['d'], by_deployment: { d: metrics } } });
  return render(
    <MemoryRouter>
      <EvalRunReport run={run} />
    </MemoryRouter>
  );
}

describe('eval report shows counts next to every percentage', () => {
  it('puts the case counts under the headline percentages', () => {
    renderRun();
    const row = screen.getByTestId('metrics-row-d');
    expect(within(row).getByText('28.6%')).toBeTruthy();
    expect(screen.getByTestId('basis-d-accuracy').textContent).toBe('2 of 6 cases, weighted');
    expect(screen.getByTestId('basis-d-error_rate').textContent).toBe('1 of 6 cases');
    expect(screen.getByTestId('basis-d-abstain_rate').textContent).toBe('1 of 6 cases');
    expect(screen.getByTestId('basis-d-macro_f1').textContent).toBe('mean over 1 question');
    expect(row.textContent).toContain('4 answered · 1 undecided · 1 errored');
  });

  it('states the question-level denominator and the unanswered cases', () => {
    renderRun();
    const text = document.body.textContent ?? '';
    expect(text).toContain('accuracy 50.0% (3 of 6 cases)');
    expect(text).toContain('4 answered · 1 undecided · 1 errored');
    expect(text).toContain('macro F1 58.3% over 2 labels');
  });

  it('says how many question answers and cases the calibration is built on', () => {
    renderRun();
    expect(document.body.textContent).toContain('Based on 7 answered question answers from 4 cases');
    expect(document.body.textContent).toContain('1 of 2 right (50%)');
  });

  it('derives counts for runs stored before counts existed', () => {
    const old = metricsFixture(0.5, { n_cases: 8, abstain_rate: 0.25, error_rate: 0.125 });
    expect(caseCounts(old)).toEqual({ cases: 8, answered: 5, abstained: 2, errored: 1, correct: null });
    expect(metricBasis('accuracy', old)).toBe('of 8 cases');
    expect(metricBasis('error_rate', old)).toBe('1 of 8 cases');
    renderRun(old);
    expect(screen.getByTestId('metrics-row-d').textContent).toContain('5 answered · 2 undecided · 1 errored');
  });

  it('formats counts', () => {
    expect(formatOf(1, 1, 'case')).toBe('1 of 1 case');
    expect(formatOf(null, 4, 'case')).toBe('of 4 cases');
  });
});
