// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RunFlowDialog } from '../RunFlowDialog';
import { useFlowHeaderActions } from './useFlowHeaderActions';

const runFlow = vi.fn();
const toastError = vi.fn();
const reportFlowRun = vi.fn();

vi.mock('@/services/flowApi', () => ({
  runFlow: (...a: unknown[]) => runFlow(...a),
  getFlowDefinition: vi.fn().mockResolvedValue({ definition_json: { nodes: [{ id: 't', type: 'trigger.webhook', config: {}, _sample: { a: 1 } }], contract: { input_schema: { type: 'object' } } } }),
}));
vi.mock('@/services/flow/triggerApi', () => ({ getLastWebhookRequest: vi.fn() }));
vi.mock('@/services/trace/flowDebugApi', () => ({ getDebugSteps: vi.fn().mockResolvedValue([]), getBreakpoints: vi.fn().mockResolvedValue([]), getDebugSnapshot: vi.fn(), setBreakpoint: vi.fn(), continueFromBreakpoint: vi.fn(), rewindRun: vi.fn() }));
vi.mock('../debug/VariableInspectorDrawer', () => ({
  VariableInspectorDrawer: ({ flowRunId }: { flowRunId: string | null }) => (flowRunId ? <div data-testid="inspector">{flowRunId}</div> : null),
}));
vi.mock('@/lib/flow-run/flowRunToast', () => ({ reportFlowRun: (...a: unknown[]) => reportFlowRun(...a) }));
vi.mock('@/lib/toast', () => ({ toast: { error: (...a: unknown[]) => toastError(...a), success: vi.fn(), info: vi.fn() } }));
vi.mock('@/contexts/FlowContext', () => ({
  useFlowContext: () => ({
    activeFlow: { id: 'flow-1', name: 'Orders', status: 'draft', nodes: [] },
    hasUnsavedChanges: false,
    saveFlow: vi.fn(),
    setFlowPublished: vi.fn(),
    getFlow: () => null,
  }),
}));

// The real hook, wired to the real dialog the way FlowsHeaderActions does it.
function Harness() {
  const header = useFlowHeaderActions();
  return (
    <>
      <span data-testid="dialog-state">{header.showRunDialog ? 'open' : 'closed'}</span>
      <button onClick={() => header.setShowRunDialog(true)}>open</button>
      <RunFlowDialog open={header.showRunDialog} flowId="flow-1" flowName="Orders" onOpenChange={header.setShowRunDialog} onRun={header.startRun} />
    </>
  );
}

async function startTest() {
  render(<Harness />);
  fireEvent.click(screen.getByText('open'));
  const start = await screen.findByTestId('flow-run-start');
  await waitFor(() => expect(start).not.toBeDisabled());
  fireEvent.click(start);
}

beforeEach(() => {
  const store = new Map<string, string>();
  Object.defineProperty(window, 'localStorage', {
    configurable: true,
    value: { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v), removeItem: (k: string) => void store.delete(k) },
  });
  runFlow.mockReset();
  toastError.mockReset();
  reportFlowRun.mockReset().mockResolvedValue(undefined);
});
afterEach(cleanup);

describe('Run test through the real useFlowHeaderActions', () => {
  it('keeps the dialog open and shows the error when run_flow fails', async () => {
    runFlow.mockRejectedValue(new Error('Server exploded while starting the run'));
    await startTest();
    await waitFor(() => expect(screen.getByTestId('flow-run-note')).toHaveTextContent('Server exploded while starting the run'));
    expect(screen.getByTestId('dialog-state')).toHaveTextContent('open');
    expect(screen.getByTestId('flow-run-start')).toBeInTheDocument();
    expect(toastError).toHaveBeenCalledWith('Could not run the flow', expect.anything());
  });

  it('opens the inspector for the run when the run id is reported', async () => {
    runFlow.mockResolvedValue({ flow_run_id: 'run-9', status: 'Completed' });
    await startTest();
    await waitFor(() => expect(reportFlowRun).toHaveBeenCalled());
    expect(runFlow).toHaveBeenCalledWith('flow-1', { a: 1 }, 'test');
    expect(await screen.findByTestId('inspector')).toHaveTextContent('run-9');
    expect(screen.queryByTestId('flow-run-note')).toBeNull();
    expect(toastError).not.toHaveBeenCalled();
  });
});
