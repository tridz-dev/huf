// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';
import { EvalFailuresTable } from '../EvalFailuresTable';
import type { EvalResultRow } from '@/services/decision/decisionEvalApi';
import { runFixture } from './fixtures';

afterEach(cleanup);

// The backend decides the label; the table only renders it. Eleven undecided cases, whatever
// their expected value, all read "Undecided", never "Wrong answer".
function row(idx: number, failure_kind: EvalResultRow['failure_kind'], expected: string): EvalResultRow {
  return {
    case_idx: idx, deployment: 'd', outcome: 'answered', correct: false, failure_kind, score: 0,
    latency_ms: 1, cost: 0, decision_call: null, error_code: null, answer: {},
    per_question: {
      urgent: {
        kind: 'judge', expected, actual: failure_kind === 'undecided' ? null : true, confidence: null,
        correct: false, abs_err: null, abstained: failure_kind === 'undecided',
      },
    },
  };
}

describe('failure labels', () => {
  it('renders the backend label for every row', () => {
    const results = [
      ...Array.from({ length: 11 }, (_, i) => row(i, 'undecided', i < 4 ? 'yes' : 'no')),
      row(11, 'wrong', 'no'),
    ];
    const run = runFixture({
      deployments: ['d'],
      cases: results.map(() => ({ state: {}, expected: {}, candidates: null, tags: '', weight: 1 })),
      results,
    });
    render(
      <MemoryRouter>
        <EvalFailuresTable run={run} />
      </MemoryRouter>
    );
    const rows = screen.getAllByTestId(/^failure-/);
    expect(rows).toHaveLength(12);
    const undecided = rows.filter((r) => r.textContent?.includes('Undecided') && !r.textContent.includes('Wrong answer'));
    expect(undecided).toHaveLength(11);
    expect(rows.filter((r) => r.textContent?.includes('Wrong answer'))).toHaveLength(1);
  });
});
