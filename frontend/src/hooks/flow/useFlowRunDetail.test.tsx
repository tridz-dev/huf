// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { announceRunChanged } from '../../lib/flow-run/runChanged';
import type { FlowRunDetail } from '../../services/flowApi';
import { useFlowRunDetail } from './useFlowRunDetail';

const mocks = vi.hoisted(() => ({ getFlowRun: vi.fn() }));
vi.mock('../../services/flowService', () => ({ flowService: { getFlowRun: mocks.getFlowRun } }));
vi.mock('./useFlowRunRoom', () => ({ useFlowRunRoom: vi.fn() }));

function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (reason?: unknown) => void;
    const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
    return { promise, resolve, reject };
}

function run(flowRunId: string, status = 'Success') {
    return { flow_run_id: flowRunId, status } as FlowRunDetail;
}

describe('useFlowRunDetail', () => {
    beforeEach(() => mocks.getFlowRun.mockReset());
    afterEach(() => vi.useRealTimers());

    it('keeps the new run when an earlier selection request resolves late', async () => {
        const requestA = deferred<FlowRunDetail>();
        const requestB = deferred<FlowRunDetail>();
        mocks.getFlowRun.mockImplementation((id: string) => id === 'A' ? requestA.promise : requestB.promise);
        const { result, rerender } = renderHook(({ id }) => useFlowRunDetail(id), { initialProps: { id: 'A' as string | null } });

        rerender({ id: 'B' });
        await act(async () => requestB.resolve(run('B')));
        expect(result.current.run?.flow_run_id).toBe('B');
        await act(async () => requestA.resolve(run('A')));
        expect(result.current.run?.flow_run_id).toBe('B');
    });

    it('uses the latest A selection in an A-B-A sequence', async () => {
        const requests = [deferred<FlowRunDetail>(), deferred<FlowRunDetail>(), deferred<FlowRunDetail>()];
        let aCalls = 0;
        mocks.getFlowRun.mockImplementation((id: string) => id === 'A' ? requests[aCalls++ === 0 ? 0 : 2].promise : requests[1].promise);
        const { result, rerender } = renderHook(({ id }) => useFlowRunDetail(id), { initialProps: { id: 'A' as string | null } });
        rerender({ id: 'B' });
        rerender({ id: 'A' });

        await act(async () => requests[2].resolve(run('A', 'Success')));
        expect(result.current.run?.status).toBe('Success');
        await act(async () => requests[0].resolve(run('A', 'Failed')));
        await act(async () => requests[1].resolve(run('B')));
        expect(result.current.run?.flow_run_id).toBe('A');
        expect(result.current.run?.status).toBe('Success');
    });

    it('hides a prior selection when the run id becomes null', async () => {
        const request = deferred<FlowRunDetail>();
        mocks.getFlowRun.mockReturnValue(request.promise);
        const { result, rerender } = renderHook(({ id }) => useFlowRunDetail(id), { initialProps: { id: 'A' as string | null } });
        rerender({ id: null });
        await act(async () => request.resolve(run('A')));
        expect(result.current.run).toBeNull();
        expect(result.current.loading).toBe(false);
    });

    it('ignores refresh and loading callbacks from an earlier selection', async () => {
        mocks.getFlowRun.mockImplementation(async (id: string) => run(id));
        const { result, rerender } = renderHook(({ id }) => useFlowRunDetail(id), { initialProps: { id: 'A' as string | null } });
        await act(async () => {});
        const staleRefresh = result.current.refreshRun;
        const staleSetLoading = result.current.setLoading;
        rerender({ id: 'B' });
        await act(async () => {});
        const callsForB = mocks.getFlowRun.mock.calls.length;

        await act(async () => {
            staleSetLoading(true);
            await staleRefresh();
        });
        expect(mocks.getFlowRun).toHaveBeenCalledTimes(callsForB);
        expect(result.current.loading).toBe(false);
    });

    it('allows only the newest overlapping response to update the run', async () => {
        const first = deferred<FlowRunDetail>();
        const second = deferred<FlowRunDetail>();
        mocks.getFlowRun.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
        const { result } = renderHook(() => useFlowRunDetail('A'));
        let refresh!: Promise<void>;
        act(() => { refresh = result.current.refreshRun(); });
        await act(async () => second.resolve(run('A', 'Success')));
        expect(result.current.run?.status).toBe('Success');
        await act(async () => first.resolve(run('A', 'Failed')));
        expect(result.current.run?.status).toBe('Success');
        await refresh;
    });

    it('keeps action loading when a notification supersedes the initial fetch', async () => {
        const initial = deferred<FlowRunDetail>();
        const notification = deferred<FlowRunDetail>();
        mocks.getFlowRun.mockReturnValueOnce(initial.promise).mockReturnValueOnce(notification.promise);
        const { result } = renderHook(() => useFlowRunDetail('A'));

        expect(result.current.loading).toBe(true);
        act(() => result.current.setLoading(true));
        act(() => announceRunChanged('A'));
        await act(async () => notification.resolve(run('A', 'Success')));
        expect(result.current.run?.status).toBe('Success');

        await act(async () => initial.resolve(run('A', 'Failed')));
        expect(result.current.run?.status).toBe('Success');
        expect(result.current.loading).toBe(true);

        act(() => result.current.setLoading(false));
        expect(result.current.loading).toBe(false);
    });

    it('skips poll ticks while a slow poll is still pending', async () => {
        vi.useFakeTimers();
        const poll = deferred<FlowRunDetail>();
        mocks.getFlowRun.mockReturnValueOnce(Promise.resolve(run('A', 'Running'))).mockReturnValueOnce(poll.promise);
        const { result } = renderHook(() => useFlowRunDetail('A'));
        await act(async () => {});
        expect(result.current.run?.status).toBe('Running');
        await act(async () => { vi.advanceTimersByTime(2000); });
        expect(mocks.getFlowRun).toHaveBeenCalledTimes(2);
        await act(async () => { vi.advanceTimersByTime(4000); });
        expect(mocks.getFlowRun).toHaveBeenCalledTimes(2);
        await act(async () => poll.resolve(run('A', 'Success')));
        expect(result.current.run?.status).toBe('Success');
    });

    it('preserves refresh rejection for the caller', async () => {
        const failure = new Error('refresh failed');
        mocks.getFlowRun.mockReturnValueOnce(Promise.resolve(run('A'))).mockRejectedValueOnce(failure);
        const { result } = renderHook(() => useFlowRunDetail('A'));
        await act(async () => {});
        await expect(result.current.refreshRun()).rejects.toBe(failure);
    });

    it('loads and exposes a normal terminal run', async () => {
        mocks.getFlowRun.mockResolvedValue(run('A'));
        const { result } = renderHook(() => useFlowRunDetail('A'));
        await act(async () => {});
        expect(result.current.run?.flow_run_id).toBe('A');
        expect(result.current.loading).toBe(false);
    });
});
