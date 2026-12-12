// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RunInspectButton } from './RunInspectButton';

const api = vi.hoisted(() => ({
  getDebugSteps: vi.fn().mockResolvedValue([]),
  getDebugSnapshot: vi.fn(),
  getBreakpoints: vi.fn().mockResolvedValue([]),
  setBreakpoint: vi.fn(),
  continueFromBreakpoint: vi.fn(),
  rewindRun: vi.fn(),
}));
vi.mock('@/services/trace/flowDebugApi', () => api);

afterEach(cleanup);

describe('RunInspectButton', () => {
  it('opens the inspector for the run', async () => {
    render(<RunInspectButton flowId="flow-1" flowRunId="run-1" />);
    expect(api.getDebugSteps).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('flow-run-inspect'));
    await waitFor(() => expect(api.getDebugSteps).toHaveBeenCalledWith('run-1'));
  });
});
