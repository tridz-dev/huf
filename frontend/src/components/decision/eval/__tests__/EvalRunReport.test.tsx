// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { EvalRunReport } from '../EvalRunReport';
import { runFixture } from './fixtures';

afterEach(cleanup);

function renderReport(run = runFixture(), props: Partial<React.ComponentProps<typeof EvalRunReport>> = {}) {
  return render(
    <MemoryRouter>
      <EvalRunReport run={run} {...props} />
    </MemoryRouter>
  );
}

describe('EvalRunReport', () => {
  it('renders the metrics table with one row per deployment', () => {
    renderReport();
    const row = screen.getByTestId('metrics-row-clef-flash');
    expect(within(row).getByText('75.0%')).toBeTruthy();
    expect(within(row).getByText('140 ms')).toBeTruthy();
    expect(screen.getByTestId('metrics-row-luna')).toBeTruthy();
    expect(screen.getByTestId('run-status').textContent).toBe('Done');
  });

  it('shows the confusion matrix and per-label stats', () => {
    renderReport();
    expect(screen.getByTestId('cm-billing-sales').textContent).toBe('1');
    expect(screen.getByText('Precision')).toBeTruthy();
  });

  it('lists failures and links to the decision call', () => {
    renderReport();
    const link = screen.getByLabelText('Open decision call DC-0002');
    expect(link.getAttribute('href')).toBe('/executions/decisions/DC-0002');
    expect(screen.queryByTestId('failure-0:clef-flash')).toBeNull();
    expect(screen.getByTestId('failure-1:clef-flash')).toBeTruthy();
  });

  it('filters failures by type and deployment', () => {
    renderReport();
    fireEvent.change(screen.getByLabelText('Failure type'), { target: { value: 'error' } });
    expect(screen.queryByTestId('failure-1:clef-flash')).toBeNull();
    expect(screen.getByTestId('failure-0:luna')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Failure type'), { target: { value: 'all' } });
    fireEvent.change(screen.getByLabelText('Deployment'), { target: { value: 'luna' } });
    expect(screen.queryByTestId('failure-1:clef-flash')).toBeNull();
  });

  it('expands a failure to show state and expected against answered', () => {
    renderReport();
    fireEvent.click(screen.getByText('#2'));
    expect(screen.getByText(/pricing/)).toBeTruthy();
    expect(screen.getByText(/expected sales · answered billing/)).toBeTruthy();
  });

  it('reads a 50% judge answer as Undecided, not a thresholded true', () => {
    const base = runFixture();
    const run = runFixture({
      results: [
        {
          ...base.results[1],
          answer: { urgent: { value: 0.5, probabilities: null, confidence: 1 } },
          per_question: { urgent: { kind: 'judge', expected: false, actual: true, confidence: 1, correct: false, abs_err: null } },
        },
      ],
    });
    renderReport(run);
    const row = screen.getByTestId('failure-1:clef-flash');
    expect(row.textContent).toContain('Undecided');
    expect(row.textContent).not.toContain('true');
    fireEvent.click(screen.getByText('#2'));
    expect(screen.getByText(/answered Undecided \(50% likely yes, 100% confident\)/)).toBeTruthy();
  });

  it('warns when the set changed and shows cancel only while active', () => {
    const onCancel = vi.fn();
    const { rerender } = renderReport(runFixture({ set_changed: true }), { canCancel: true, onCancel });
    expect(screen.getByText(/cases in this set have changed/)).toBeTruthy();
    expect(screen.queryByText('Cancel run')).toBeNull();
    rerender(
      <MemoryRouter>
        <EvalRunReport run={runFixture({ status: 'Running', progress: { done: 2, total: 8 } })} canCancel onCancel={onCancel} />
      </MemoryRouter>
    );
    fireEvent.click(screen.getByText('Cancel run'));
    expect(onCancel).toHaveBeenCalled();
  });
});
