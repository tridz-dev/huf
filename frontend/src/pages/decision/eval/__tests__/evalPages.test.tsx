// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { runFixture } from '@/components/decision/eval/__tests__/fixtures';

const perms = vi.hoisted(() => ({ author: true, run: true }));
const api = vi.hoisted(() => ({
  listEvalSets: vi.fn(),
  getEvalRun: vi.fn(),
  cancelEvalRun: vi.fn(),
  listEvalRuns: vi.fn(),
  compareEvalRuns: vi.fn(),
  ACTIVE_STATUSES: ['Queued', 'Running'],
  useEvalRun: vi.fn(),
}));

vi.mock('@/contexts/PermissionsContext', () => ({
  usePermissions: () => ({
    isLoading: false,
    hasCapability: (c: string) => (c === 'decision.author' ? perms.author : c === 'decision.run' ? perms.run : false),
  }),
}));
vi.mock('@/services/decision/decisionEvalApi', () => api);
vi.mock('@/components/decision/RuntimeDisabledBanner', () => ({
  RuntimeDisabledBanner: () => <div role="status">Decision Runtime is off</div>,
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }));

import EvalRunPage from '../EvalRunPage';
import EvalSetsPage from '../EvalSetsPage';

function renderAt(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/decision-evals" element={<EvalSetsPage />} />
        <Route path="/decision-evals/runs/:run" element={<EvalRunPage />} />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => {
  perms.author = true;
  api.listEvalSets.mockResolvedValue([]);
  api.listEvalRuns.mockResolvedValue([]);
  api.useEvalRun.mockReturnValue({ run: null, loading: false, error: null, reload: vi.fn() });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('EvalSetsPage', () => {
  it('shows the kill-switch banner and the empty state', async () => {
    renderAt('/decision-evals');
    expect(screen.getByRole('status').textContent).toContain('Decision Runtime is off');
    await waitFor(() => expect(screen.getByText('No evaluation sets yet')).toBeTruthy());
  });

  it('shows a loading skeleton before sets arrive', () => {
    api.listEvalSets.mockReturnValue(new Promise(() => {}));
    renderAt('/decision-evals');
    expect(screen.getByTestId('eval-sets-loading')).toBeTruthy();
  });

  it('lists sets with the last accuracy', async () => {
    api.listEvalSets.mockResolvedValue([
      { name: 'EVS-1', title: 'March tickets', policy: 'route-ticket', case_count: 12, modified: '2026-12-01 10:00:00', last_run: 'EVR-3', last_accuracy: 0.9 },
    ]);
    renderAt('/decision-evals');
    await waitFor(() => expect(screen.getByTestId('set-row-EVS-1')).toBeTruthy());
    expect(screen.getByText('90.0%')).toBeTruthy();
    expect(screen.getByText('March tickets')).toBeTruthy();
  });

  it('denies a user without the author capability', () => {
    perms.author = false;
    renderAt('/decision-evals');
    expect(screen.getByText('You do not have access')).toBeTruthy();
    expect(api.listEvalSets).not.toHaveBeenCalled();
  });
});

describe('EvalRunPage', () => {
  it('shows not found when the run cannot be loaded', () => {
    renderAt('/decision-evals/runs/EVR-9');
    expect(screen.getByText('Run not found')).toBeTruthy();
  });

  it('renders the report for a loaded run', () => {
    api.useEvalRun.mockReturnValue({ run: runFixture(), loading: false, error: null, reload: vi.fn() });
    renderAt('/decision-evals/runs/EVR-00001');
    expect(screen.getByTestId('run-status').textContent).toBe('Done');
    expect(screen.getByText('Compare runs')).toBeTruthy();
  });

  it('denies a user without the author capability', () => {
    perms.author = false;
    renderAt('/decision-evals/runs/EVR-1');
    expect(screen.getByText('You do not have access')).toBeTruthy();
  });
});
