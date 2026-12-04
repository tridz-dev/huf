// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { gatewayFixture } from '@/components/whatsapp/overview/fixtures';
import { getSetupStatus } from '@/services/whatsappHealthApi';
import { SETUP_POLL_MS, useSetupStatus } from './useSetupStatus';

vi.mock('@/services/whatsappHealthApi', () => ({ getSetupStatus: vi.fn() }));

type StatusResult = Awaited<ReturnType<typeof getSetupStatus>>;

function response(name: string, stage: string): StatusResult {
  return { ok: true, data: { success: true, connector_available: true, gateway: gatewayFixture({ name, setup_stage: stage }) } };
}

function deferStatus() {
  let complete!: (value: StatusResult) => void;
  let fail!: (reason: Error) => void;
  vi.mocked(getSetupStatus).mockImplementationOnce(() => new Promise((resolve, reject) => {
    complete = resolve;
    fail = reject;
  }));
  return { complete: (value: StatusResult) => complete(value), fail: (error: Error) => fail(error) };
}

beforeEach(() => vi.resetAllMocks());
afterEach(() => vi.useRealTimers());

describe('setup-status request ownership', () => {
  it('ignores a previous gateway result and retained refresh callback', async () => {
    const previous = deferStatus();
    const current = deferStatus();
    const { result, rerender } = renderHook(({ gateway }) => useSetupStatus(gateway, false), {
      initialProps: { gateway: 'A' },
    });
    const oldRefresh = result.current.refresh;
    rerender({ gateway: 'B' });
    await act(async () => current.complete(response('B', 'live')));
    await act(async () => previous.complete(response('A', 'receiving')));
    expect(result.current.gateway?.name).toBe('B');
    await act(async () => oldRefresh());
    expect(getSetupStatus).toHaveBeenCalledTimes(2);
  });

  it('stays cleared when the gateway is removed before a request finishes', async () => {
    const previous = deferStatus();
    const { result, rerender } = renderHook(({ gateway }) => useSetupStatus(gateway, false), {
      initialProps: { gateway: 'A' as string | undefined },
    });
    rerender({ gateway: undefined });
    await act(async () => previous.complete(response('A', 'live')));
    expect(result.current).toMatchObject({ loaded: true, gateway: null, stage: null });
  });

  it.each([true, false])('preserves poll ordering with first completion before the second: %s', async (firstCompletesFirst) => {
    vi.useFakeTimers();
    const first = deferStatus();
    const second = deferStatus();
    const { result } = renderHook(() => useSetupStatus('A', true));
    act(() => vi.advanceTimersByTime(SETUP_POLL_MS));
    if (firstCompletesFirst) {
      await act(async () => first.complete(response('A', 'receiving')));
      expect(result.current.stage).toBe('receiving');
      await act(async () => second.complete(response('A', 'live')));
    } else {
      await act(async () => second.complete(response('A', 'live')));
      await act(async () => first.complete(response('A', 'receiving')));
    }
    expect(result.current.stage).toBe('live');
  });

  it('reports a current rejected refresh and preserves the last successful stage', async () => {
    const initial = deferStatus();
    const refresh = deferStatus();
    const { result } = renderHook(() => useSetupStatus('A', false));
    await act(async () => initial.complete(response('A', 'live')));
    await act(async () => {
      const request = result.current.refresh();
      refresh.fail(new Error('Unavailable'));
      await request;
    });
    expect(result.current).toMatchObject({ loaded: true, error: 'Could not load setup status.', stage: 'live' });
  });
});
