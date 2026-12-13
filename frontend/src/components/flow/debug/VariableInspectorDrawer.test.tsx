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
  forkRunWithOverrides: vi.fn(),
}));
vi.mock('@/services/trace/flowDebugApi', () => api);
const labels = vi.hoisted(() => ({ getFlowStepLabels: vi.fn() }));
vi.mock('@/services/flowApi', () => labels);

const STEP = { seq: 1, node_id: 'n1', bytes: 10, truncated: false };

function show(flowRunId: string | null = 'run-1') {
  render(<VariableInspectorDrawer open onOpenChange={() => {}} flowId="flow-1" flowRunId={flowRunId} />);
}

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.getDebugSteps.mockResolvedValue([STEP]);
  api.getBreakpoints.mockResolvedValue([]);
  api.getDebugSnapshot.mockResolvedValue({ ...STEP, variables: { input: { a: 1 } } });
  labels.getFlowStepLabels.mockReset();
  labels.getFlowStepLabels.mockImplementation(async (items: unknown[]) => items.map(() => null));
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

  it('lists the steps of a router run by title, with the node id as a hint', async () => {
    // Real payload shape: get_debug_steps returns one row per executed node, ids as stored in the flow.
    const steps = [
      { seq: 1, node_id: 't', bytes: 90, truncated: false },
      { seq: 2, node_id: 'r', bytes: 120, truncated: false },
      { seq: 3, node_id: 'billing', bytes: 150, truncated: false },
    ];
    api.getDebugSteps.mockResolvedValue(steps);
    labels.getFlowStepLabels.mockResolvedValue(['Flow: QA router > Webhook trigger', 'Flow: QA router > Let AI choose', null]);
    show();
    const first = await screen.findByTestId('inspector-step-1');
    await waitFor(() => expect(first.textContent).toContain('Webhook trigger'));
    expect(first.textContent).toContain('t');
    expect(screen.getByTestId('inspector-step-2').textContent).toContain('Let AI choose');
    expect(screen.getByTestId('inspector-step-3').textContent).toBe('billing');
  });

  it('treats a non-list steps reply as no steps', async () => {
    api.getDebugSteps.mockResolvedValue('t r billing');
    show();
    expect(await screen.findByTestId('inspector-no-steps')).toBeTruthy();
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

  it('shows server-redacted values as given and never asks for raw data', async () => {
    api.getDebugSnapshot.mockResolvedValue({ ...STEP, variables: { api_key: '[redacted]', email: '[email]' }, cut: true });
    show();
    fireEvent.click(await screen.findByTestId('inspector-step-1'));
    await waitFor(() => expect(screen.getByTestId('inspector-variables').textContent).toContain('[redacted]'));
    expect(screen.getByTestId('inspector-cut')).toBeTruthy();
    expect(Object.keys(api.getDebugSnapshot.mock.calls[0]).length).toBe(3);
    expect(screen.getByTestId('inspector-variables').textContent).not.toContain('sk-');
  });

  it('does not load snapshots when closed', () => {
    render(<VariableInspectorDrawer open={false} onOpenChange={() => {}} flowId="flow-1" flowRunId="run-1" />);
    expect(api.getDebugSteps).not.toHaveBeenCalled();
  });

  it('forks with the typed changes', async () => {
    api.forkRunWithOverrides.mockResolvedValue({ flow_run_id: 'run-2', forked_from: 'run-1', start_node_id: 'n1' });
    show();
    fireEvent.click(await screen.findByTestId('inspector-step-1'));
    fireEvent.change(await screen.findByTestId('inspector-overrides'), { target: { value: '{"vars": {"a": 2}}' } });
    fireEvent.click(screen.getByTestId('inspector-fork'));
    await waitFor(() => expect(api.forkRunWithOverrides).toHaveBeenCalledWith('run-1', 'n1', { vars: { a: 2 } }, 1));
    expect((await screen.findByTestId('inspector-forked')).textContent).toContain('run-2');
  });

  it('refuses changes that are not JSON', async () => {
    show();
    fireEvent.click(await screen.findByTestId('inspector-step-1'));
    fireEvent.change(await screen.findByTestId('inspector-overrides'), { target: { value: '{nope' } });
    fireEvent.click(screen.getByTestId('inspector-fork'));
    expect((await screen.findByTestId('inspector-error')).textContent).toContain('valid JSON');
    expect(api.forkRunWithOverrides).not.toHaveBeenCalled();
  });
});
