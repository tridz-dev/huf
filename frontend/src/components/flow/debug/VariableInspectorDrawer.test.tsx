// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { VariableInspectorDrawer } from './VariableInspectorDrawer';

const api = vi.hoisted(() => ({
  getDebugSteps: vi.fn(),
  getDebugSnapshot: vi.fn(),
  getBreakpoints: vi.fn(),
  setBreakpoint: vi.fn(),
  continueFromBreakpoint: vi.fn(),
  rewindRun: vi.fn(),
}));
vi.mock('@/services/flowDebugApi', () => api);

const STEP = { seq: 1, node_id: 'n1', bytes: 10, truncated: false };

function show(flowRunId: string | null = 'run-1') {
  render(<VariableInspectorDrawer open onOpenChange={() => {}} flowId="flow-1" flowRunId={flowRunId} />);
}

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.getDebugSteps.mockResolvedValue([STEP]);
  api.getBreakpoints.mockResolvedValue([]);
  api.getDebugSnapshot.mockResolvedValue({ ...STEP, variables: { input: { a: 1 } } });
});
afterEach(cleanup);

describe('VariableInspectorDrawer', () => {
  it('loads nothing without a run', () => {
    show(null);
    expect(screen.getByTestId('inspector-empty')).toBeTruthy();
    expect(api.getDebugSteps).not.toHaveBeenCalled();
  });

  it('shows the variables of a picked step', async () => {
    show();
    fireEvent.click(await screen.findByTestId('inspector-step-1'));
    await waitFor(() => expect(screen.getByTestId('inspector-variables').textContent).toContain('"a": 1'));
    expect(api.getDebugSnapshot).toHaveBeenCalledWith('run-1', 'n1', 1);
  });

  it('shows the permission error instead of crashing', async () => {
    api.getDebugSteps.mockRejectedValue(new Error('You can only debug your own test runs.'));
    show();
    expect((await screen.findByTestId('inspector-error')).textContent).toContain('your own');
  });

  it('toggles a breakpoint', async () => {
    api.setBreakpoint.mockResolvedValue(['n1']);
    show();
    fireEvent.click(await screen.findByTestId('inspector-breakpoint-1'));
    await waitFor(() => expect(api.setBreakpoint).toHaveBeenCalledWith('flow-1', 'n1', true));
  });

  it('continues and rewinds', async () => {
    api.continueFromBreakpoint.mockResolvedValue({ continued: true });
    api.rewindRun.mockResolvedValue({ rewound_to: 'n1' });
    show();
    fireEvent.click(await screen.findByTestId('inspector-step-1'));
    fireEvent.click(await screen.findByTestId('inspector-continue'));
    await waitFor(() => expect(api.continueFromBreakpoint).toHaveBeenCalledWith('run-1'));
    fireEvent.click(screen.getByTestId('inspector-rewind'));
    await waitFor(() => expect(api.rewindRun).toHaveBeenCalledWith('run-1', 'n1'));
  });
});
