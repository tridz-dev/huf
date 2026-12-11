// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { EvalRunReport } from '../EvalRunReport';
import { failingQuestions } from '../EvalFailuresTable';
import { CURRENT_METRICS_VERSION, describeCounts, metricsVersionOf, questionCounts } from '../evalFormat';
import { metricsFixture, runFixture } from './fixtures';

afterEach(cleanup);

const UNDECIDED = '__undecided__';
const longAnswer = 'Undecided (50% likely yes, 100% confident) and a much longer trailing description of the answer';

// 12 cases. Queue: 12 decided. Urgent: 1 decided, 11 undecided (judge sat on 0.5).
function urgentMetrics(version: number | undefined) {
  const calibration = (points: number, undecided: number) => ({
    bins: points ? [{ lo: 0.9, hi: 1, count: points, mean_conf: 0.9, accuracy: 1 }] : [],
    ece: points ? 0.1 : null,
    brier: points ? 0.01 : null,
    n_points: points,
    n_cases: points,
    n_undecided_excluded: undecided,
  });
  const base = metricsFixture(0.1, {
    n_cases: 12,
    n_answered: 1,
    n_abstained: 11,
    n_errored: 0,
    n_correct: 1,
    abstain_rate: 11 / 12,
    error_rate: 0,
    per_question: {
      queue: {
        type: 'select', n: 12, n_answered: 12, n_decided: 12, n_undecided: 0, n_errored: 0, n_unanswered: 0, n_correct: 12,
        accuracy: 1, answered_accuracy: 1, answered_rate: 1, undecided_rate: 0,
        confusion: { a: { a: 12 } }, per_label: { a: { precision: 1, recall: 1, f1: 1, support: 12 } },
        ...(version ? { calibration: calibration(12, 0) } : {}),
      },
      urgent: {
        type: 'judge', n: 12, n_answered: 1, n_decided: 1, n_undecided: 11, n_errored: 0, n_unanswered: 11, n_correct: 1,
        accuracy: 1 / 12, answered_accuracy: 1, answered_rate: 1 / 12, undecided_rate: 11 / 12,
        confusion: { true: { true: 1, [UNDECIDED]: 11 } }, per_label: { true: { precision: 1, recall: 1 / 12, f1: 0.15, support: 12 } },
        ...(version ? { calibration: calibration(1, 11) } : {}),
      },
    },
    calibration: calibration(13, 11),
  });
  return { ...(version ? { metrics_version: version } : {}), deployments: ['d'], by_deployment: { d: base } };
}

function renderRun(version: number | undefined, extra: Parameters<typeof EvalRunReport>[0] extends infer P ? Partial<P> : never = {}) {
  const run = runFixture({
    deployments: ['d'],
    metrics: urgentMetrics(version),
    cases: [{ state: {}, expected: { queue: 'a', urgent: 'yes' }, candidates: null, tags: '', weight: 1 }],
    results: [
      {
        case_idx: 0, deployment: 'd', outcome: 'answered', correct: false, failure_kind: 'undecided', score: 0.5, latency_ms: 1, cost: 0,
        decision_call: null, error_code: null,
        answer: { urgent: { value: 0.5, confidence: 1 } },
        per_question: {
          queue: { kind: 'select', expected: 'a', actual: 'a', confidence: 0.9, correct: true, abs_err: null },
          urgent: { kind: 'judge', expected: 'yes', actual: null, confidence: null, correct: false, abs_err: null, abstained: true },
        },
      },
    ],
  });
  return render(
    <MemoryRouter>
      <EvalRunReport run={run} {...extra} />
    </MemoryRouter>
  );
}

describe('eval report uses one set of numbers', () => {
  it('derives every count string from the same fields', () => {
    expect(describeCounts({ answered: 1, undecided: 11, errored: 0 })).toBe('1 answered · 11 undecided · 0 errored');
    const urgent = urgentMetrics(2).by_deployment.d.per_question.urgent;
    const c = questionCounts(urgent);
    expect(c.answered + c.undecided + c.errored).toBe(c.total);
  });

  it('headline, question header and matrix agree on the urgent question', () => {
    renderRun(2);
    expect(screen.getByTestId('case-breakdown').textContent).toBe('1 answered · 11 undecided · 0 errored');
    expect(within(screen.getByTestId('metrics-row-d')).getByTestId('basis-d-abstain_rate').textContent).toBe('11 of 12 cases');
    fireEvent.change(screen.getAllByLabelText('Question')[0], { target: { value: 'urgent' } });
    expect(screen.getByTestId('question-counts').textContent).toBe('1 answered · 11 undecided · 0 errored');
    expect(screen.getByTestId('undecided-count').textContent).toBe('11');
    expect(screen.getByTestId(`cm-true-${UNDECIDED}`).textContent).toBe('11');
    expect(document.body.textContent).not.toContain('unanswered');
    expect(document.body.textContent).not.toMatch(/abstain/i);
  });

  it('scopes calibration to the selected question', () => {
    renderRun(2);
    expect(document.body.textContent).toContain('Based on 12 answered question answers');
    fireEvent.change(screen.getAllByLabelText('Question')[0], { target: { value: 'urgent' } });
    expect(document.body.textContent).toContain('Based on 1 answered question answer ');
    expect(document.body.textContent).toContain('11 undecided left out');
  });

  it('says no answered cases when a question has no calibration points', () => {
    const run = runFixture({ deployments: ['d'], metrics: urgentMetrics(2) });
    const urgent = run.metrics.by_deployment.d.per_question.urgent;
    urgent.calibration = { bins: [], ece: null, brier: null, n_points: 0, n_cases: 0, n_undecided_excluded: 12 };
    render(
      <MemoryRouter>
        <EvalRunReport run={run} />
      </MemoryRouter>
    );
    fireEvent.change(screen.getAllByLabelText('Question')[0], { target: { value: 'urgent' } });
    expect(screen.getByTestId('calibration-empty').textContent).toContain('No answered cases');
  });
});

describe('runs computed by an older version', () => {
  it('reads a missing version as 1 and shows the note with a Recompute action', () => {
    expect(metricsVersionOf({ metrics: urgentMetrics(undefined) })).toBe(1);
    const onRecompute = vi.fn();
    renderRun(undefined, { onRecompute });
    expect(screen.getByTestId('older-metrics-note').textContent).toContain('older version');
    fireEvent.click(screen.getByRole('button', { name: 'Recompute' }));
    expect(onRecompute).toHaveBeenCalledTimes(1);
  });

  it('does not offer calibration for the question when it was not stored', () => {
    renderRun(undefined);
    expect(screen.getByTestId('calibration-needs-recompute')).toBeTruthy();
    expect(document.body.textContent).not.toContain('Based on');
  });

  it('shows no note for a current run', () => {
    renderRun(CURRENT_METRICS_VERSION);
    expect(screen.queryByTestId('older-metrics-note')).toBeNull();
  });
});

describe('failures table answered cell', () => {
  it('wraps the probability and confidence instead of truncating them', () => {
    renderRun(2);
    const cell = screen.getByTestId('answered-0:d');
    expect(cell.className).toContain('whitespace-normal');
    expect(cell.className).not.toContain('truncate');
    expect(cell.textContent).toContain('50% likely yes, 100% confident');
    expect(longAnswer.length).toBeGreaterThan(60);
  });

  it('names only the failing question by default, not every question of the case', () => {
    renderRun(2);
    const cell = screen.getByTestId('answered-0:d');
    expect(cell.textContent).toContain('urgent');
    expect(cell.textContent).not.toContain('queue');
    expect(screen.getByTestId('failure-0:d').textContent).not.toContain('queue');
  });

  it('picks the filtered question, else the missed ones, else all', () => {
    const pq: Parameters<typeof failingQuestions>[0] = {
      a: { kind: 'select', expected: 'x', actual: 'x', confidence: 1, correct: true, abs_err: null },
      b: { kind: 'select', expected: 'x', actual: 'y', confidence: 1, correct: false, abs_err: null },
    };
    expect(failingQuestions(pq, 'all')).toEqual(['b']);
    expect(failingQuestions(pq, 'a')).toEqual(['a']);
    expect(failingQuestions({ a: pq.a }, 'all')).toEqual(['a']);
  });
});
