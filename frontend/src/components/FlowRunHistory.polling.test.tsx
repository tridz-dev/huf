// @vitest-environment jsdom
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flowService } from '../services/flowService';
import type { FlowRunSummary } from '../services/flowApi';
import { FlowRunHistory } from './FlowRunHistory';

vi.mock('../services/flowService', () => ({
  flowService: { listFlowRuns: vi.fn() },
}));
vi.mock('@/lib/serverTime', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/serverTime')>();
  return { ...actual, useSiteTimezone: () => null };
});
vi.mock('@/contexts/UserContext', () => ({ useUser: () => ({ user: null }) }));
vi.mock('@/hooks/flow/useFlowPermissions', () => ({ useFlowPermissions: () => ({ canManage: true }) }));
vi.mock('@/lib/ui/responsive', () => ({ useViewport: () => ({ isPhone: false }) }));

function run(name: string, flowId: string, status: FlowRunSummary['status']): FlowRunSummary {
  return {
    name,
    flow_id: flowId,
    flow_version: 1,
    mode: 'real',
    run_mode: 'Real',
    status,
    current_node_id: 'start',
    hop_count: 0,
    trigger_type: 'manual',
    flow_name: `Flow ${flowId}`,
    stale: false,
    can_mark_failed: false,
    started_at: '2026-12-02T08:00:00Z',
    completed_at: status === 'Success' ? '2026-12-02T08:00:01Z' : null,
    run_number: 1,
  };
}

function view(flowId = 'f1') {
  return render(
    <FlowRunHistory flowId={flowId} open onOpenChange={() => {}} onSelectRun={() => {}} />
  );
}

async function flushPromises() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

function setHidden(hidden: boolean) {
  Object.defineProperty(document, 'hidden', { configurable: true, value: hidden });
  document.dispatchEvent(new Event('visibilitychange'));
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe('FlowRunHistory polling', () => {
  let hiddenDescriptor: PropertyDescriptor | undefined;

  beforeEach(() => {
    hiddenDescriptor = Object.getOwnPropertyDescriptor(document, 'hidden');
    Object.defineProperty(document, 'hidden', { configurable: true, value: false });
    vi.mocked(flowService.listFlowRuns).mockReset();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    if (hiddenDescriptor) Object.defineProperty(document, 'hidden', hiddenDescriptor);
    else Reflect.deleteProperty(document, 'hidden');
  });

  it('polls active runs every three seconds, then keeps a five-second refresh after completion', async () => {
    vi.useFakeTimers();
    vi.mocked(flowService.listFlowRuns)
      .mockResolvedValueOnce([run('run-1', 'f1', 'Running')])
      .mockResolvedValue([run('run-1', 'f1', 'Success')]);

    view();
    await flushPromises();
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('flow-run-row-run-1')).toHaveAttribute('data-run-status', 'Running');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2999);
    });
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('flow-run-row-run-1')).toHaveAttribute('data-run-status', 'Success');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4999);
    });
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(3);
  });

  it('skips hidden-tab timer and visibility ticks, then refreshes immediately on return', async () => {
    vi.useFakeTimers();
    vi.mocked(flowService.listFlowRuns).mockResolvedValue([run('done-1', 'f1', 'Success')]);

    view();
    await flushPromises();
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(1);

    await act(async () => {
      setHidden(true);
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(1);

    await act(async () => {
      setHidden(false);
    });
    await flushPromises();
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(2);
  });

  it('ignores an older flow response after switching to a newer flow', async () => {
    const oldResponse = deferred<FlowRunSummary[]>();
    vi.mocked(flowService.listFlowRuns).mockImplementation((flowId) =>
      flowId === 'f1' ? oldResponse.promise : Promise.resolve([run('new-run', 'f2', 'Success')])
    );

    const { rerender } = view('f1');
    expect(flowService.listFlowRuns).toHaveBeenCalledWith('f1');

    rerender(<FlowRunHistory flowId="f2" open onOpenChange={() => {}} onSelectRun={() => {}} />);
    expect(await screen.findByTestId('flow-run-row-new-run')).toBeInTheDocument();

    await act(async () => {
      oldResponse.resolve([run('old-run', 'f1', 'Success')]);
      await oldResponse.promise;
    });

    expect(screen.getByTestId('flow-run-row-new-run')).toBeInTheDocument();
    expect(screen.queryByTestId('flow-run-row-old-run')).not.toBeInTheDocument();
  });

  it('clears recurring polls when the history sheet unmounts', async () => {
    vi.useFakeTimers();
    vi.mocked(flowService.listFlowRuns).mockResolvedValue([run('done-1', 'f1', 'Success')]);

    const { unmount } = view();
    await flushPromises();
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(1);
    unmount();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(flowService.listFlowRuns).toHaveBeenCalledTimes(1);
  });
});
