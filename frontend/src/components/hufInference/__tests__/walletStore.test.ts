import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const { statusMock } = vi.hoisted(() => ({ statusMock: vi.fn() }));
vi.mock('@/services/hufInferenceApi', () => ({ getConnectionStatus: statusMock }));

import {
  refreshWallet, getWalletState, setWalletBalance, waitForBalanceAbove, __resetWalletStore,
} from '../walletStore';

describe('walletStore', () => {
  beforeEach(() => {
    __resetWalletStore();
    statusMock.mockReset();
  });
  afterEach(() => vi.useRealTimers());

  it('dedupes concurrent refreshes', async () => {
    statusMock.mockResolvedValue({ connected: true, balance_usd: 3 });
    await Promise.all([refreshWallet(), refreshWallet()]);
    expect(statusMock).toHaveBeenCalledTimes(1);
    expect(getWalletState()).toEqual({ status: 'connected', balanceUsd: 3, loading: false });
  });

  it('marks disconnected', async () => {
    statusMock.mockResolvedValue({ connected: false, balance_usd: null });
    await refreshWallet();
    expect(getWalletState().status).toBe('disconnected');
    expect(getWalletState().balanceUsd).toBeNull();
  });

  it('setWalletBalance is optimistic', () => {
    setWalletBalance(9);
    expect(getWalletState()).toMatchObject({ status: 'connected', balanceUsd: 9 });
  });

  it('waitForBalanceAbove resolves when balance rises', async () => {
    vi.useFakeTimers();
    statusMock
      .mockResolvedValueOnce({ connected: true, balance_usd: 0 })
      .mockResolvedValueOnce({ connected: true, balance_usd: 0 })
      .mockResolvedValue({ connected: true, balance_usd: 9 });
    const p = waitForBalanceAbove(0, { intervalMs: 1000, timeoutMs: 30000 });
    await vi.advanceTimersByTimeAsync(5000);
    await expect(p).resolves.toEqual({ risen: true, balanceUsd: 9 });
  });

  it('waitForBalanceAbove times out', async () => {
    vi.useFakeTimers();
    statusMock.mockResolvedValue({ connected: true, balance_usd: 0 });
    const p = waitForBalanceAbove(0, { intervalMs: 1000, timeoutMs: 3000 });
    await vi.advanceTimersByTimeAsync(10000);
    await expect(p).resolves.toEqual({ risen: false, balanceUsd: 0 });
  });
});
