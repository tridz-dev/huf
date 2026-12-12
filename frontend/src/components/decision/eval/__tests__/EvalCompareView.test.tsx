// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EvalCompare } from '@/services/decision/decisionEvalApi';

const api = vi.hoisted(() => ({ listEvalRuns: vi.fn(), compareEvalRuns: vi.fn() }));
vi.mock('@/services/decision/decisionEvalApi', () => api);

import { EvalCompareView } from '../EvalCompareView';

const metricKeys = ['accuracy', 'macro_f1', 'mae', 'abstain_rate', 'error_rate', 'p50_latency_ms', 'p95_latency_ms', 'total_cost', 'cost_per_correct'] as const;
const metrics = (accuracy: number) =>
  Object.fromEntries([...metricKeys.map((k) => [k, k === 'accuracy' ? accuracy : 0.1]), ['n_cases', 4]]) as EvalCompare['rows'][number]['metrics'];
const deltas = (accuracy: number) => Object.fromEntries(metricKeys.map((k) => [k, k === 'accuracy' ? accuracy : 0])) as NonNullable<EvalCompare['rows'][number]['deltas']>;

const compare: EvalCompare = {
  runs: [
    { name: 'EVR-1', eval_set: 'S', policy_version: 1, deployments: ['d1'], status: 'Done', finished_at: null },
    { name: 'EVR-2', eval_set: 'S', policy_version: 2, deployments: ['d1'], status: 'Done', finished_at: null },
  ],
  rows: [
    { run: 'EVR-1', deployment: 'd1', policy_version: 1, metrics: metrics(0.5), deltas: null },
    { run: 'EVR-2', deployment: 'd1', policy_version: 2, metrics: metrics(0.75), deltas: deltas(0.25) },
  ],
  same_set: true,
  fingerprint_match: true,
  case_diffs: [{ case_idx: 2, deployment: 'd1', by_run: { 'EVR-1': false, 'EVR-2': true } }],
};

beforeEach(() => {
  api.listEvalRuns.mockResolvedValue([
    { name: 'EVR-1', status: 'Done', policy_version: 1 },
    { name: 'EVR-2', status: 'Done', policy_version: 2 },
    { name: 'EVR-3', status: 'Failed', policy_version: 2 },
  ]);
  api.compareEvalRuns.mockResolvedValue(compare);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('EvalCompareView', () => {
  it('offers only other finished runs, then shows deltas and flipped cases', async () => {
    render(
      <MemoryRouter>
        <EvalCompareView baseRun="EVR-1" evalSet="S" />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByLabelText('Compare with EVR-2')).toBeTruthy());
    expect(screen.queryByLabelText('Compare with EVR-1')).toBeNull();
    expect(screen.queryByLabelText('Compare with EVR-3')).toBeNull();
    fireEvent.click(screen.getByLabelText('Compare with EVR-2'));
    await waitFor(() => expect(screen.getByTestId('delta-EVR-2-d1-accuracy').textContent).toContain('+25.0 pts'));
    expect(api.compareEvalRuns).toHaveBeenCalledWith(['EVR-1', 'EVR-2']);
    expect(screen.queryByTestId('delta-EVR-1-d1-accuracy')).toBeNull();
    expect(screen.getByText('#3')).toBeTruthy();
    expect(screen.getByText('Correct')).toBeTruthy();
    expect(screen.getByText('Wrong')).toBeTruthy();
  });

  it('warns and hides case differences when the cases changed', async () => {
    api.compareEvalRuns.mockResolvedValue({ ...compare, fingerprint_match: false, case_diffs: [] });
    render(
      <MemoryRouter>
        <EvalCompareView baseRun="EVR-1" evalSet="S" initialOthers={['EVR-2']} />
      </MemoryRouter>
    );
    await waitFor(() => expect(screen.getByText(/cases changed between these runs/)).toBeTruthy());
    expect(screen.queryByText(/Cases that changed/)).toBeNull();
  });
});
