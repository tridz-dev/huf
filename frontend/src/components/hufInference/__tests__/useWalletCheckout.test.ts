// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';

const m = vi.hoisted(() => ({
  requestOtp: vi.fn(),
  verifyAndConnect: vi.fn(),
  createRechargeOrder: vi.fn(),
  completeMockPayment: vi.fn(),
  getHufRechargeLink: vi.fn(),
  open: vi.fn(),
  wait: vi.fn(),
  refresh: vi.fn(),
  toast: vi.fn(),
}));
vi.mock('@/lib/toast', () => ({ toast: { success: m.toast } }));
vi.mock('@/services/hufInferenceApi', () => ({
  requestOtp: m.requestOtp,
  verifyAndConnect: m.verifyAndConnect,
  createRechargeOrder: m.createRechargeOrder,
  completeMockPayment: m.completeMockPayment,
  getHufRechargeLink: m.getHufRechargeLink,
  hufInferenceErrorMessage: (e: Error) => e.message,
  microsToUsd: (n: number) => n / 1_000_000,
}));
vi.mock('@/lib/payments/razorpayCheckout', () => ({ openRazorpayCheckout: m.open }));
vi.mock('../walletStore', () => ({
  getWalletState: () => ({ balanceUsd: 1 }),
  refreshWallet: m.refresh,
  waitForBalanceAbove: m.wait,
}));

import { useWalletCheckout } from '../useWalletCheckout';
import { fmt } from '../walletCopy';

const order = { order_id: 'o1', key_id: 'k', amount: 1000, currency: 'USD', credit_usd_micros: 10_000_000, fee_usd_micros: 800_000 };

beforeEach(() => {
  Object.values(m).forEach((f) => f.mockReset());
  m.refresh.mockResolvedValue(undefined);
  m.wait.mockResolvedValue({ risen: true, balanceUsd: 10 });
  m.requestOtp.mockResolvedValue(undefined);
  m.verifyAndConnect.mockResolvedValue({ connected: true, models: 1 });
});

describe('useWalletCheckout', () => {
  it('sendCode moves to code with a 30s cooldown', async () => {
    const { result } = renderHook(() => useWalletCheckout('setup'));
    await act(() => result.current.sendCode('a@b.co'));
    expect(result.current.phase).toBe('code');
    expect(result.current.cooldown).toBe(30);
  });

  it('verify then pays and reaches done with server credit', async () => {
    m.createRechargeOrder.mockResolvedValue(order);
    m.open.mockResolvedValue({ status: 'paid', paymentId: 'p', orderId: 'o1' });
    const { result } = renderHook(() => useWalletCheckout('setup'));
    await act(() => result.current.sendCode('a@b.co'));
    await act(() => result.current.verify('123456'));
    expect(result.current.phase).toBe('done');
    expect(result.current.result).toEqual({ creditUsd: 10, delayed: false });
    expect(m.refresh).toHaveBeenCalled();
  });

  it('shows the ready toast even when the view unmounts during the wallet refresh', async () => {
    m.createRechargeOrder.mockResolvedValue(order);
    m.open.mockResolvedValue({ status: 'paid', paymentId: 'p', orderId: 'o1' });
    const { result, unmount } = renderHook(() => useWalletCheckout('setup'));
    // refreshing the wallet swaps the parent view, which unmounts the dialog
    m.refresh.mockImplementation(async () => unmount());
    await act(() => result.current.sendCode('a@b.co'));
    await act(() => result.current.verify('123456'));
    expect(m.toast).toHaveBeenCalledTimes(1);
    expect(m.toast).toHaveBeenCalledWith(fmt('toast_ready', { credit: '$10.00' }));
  });

  it('dismissed goes to retry; second attempt succeeds', async () => {
    m.createRechargeOrder.mockResolvedValue(order);
    m.open.mockResolvedValueOnce({ status: 'dismissed' }).mockResolvedValueOnce({ status: 'paid', paymentId: 'p', orderId: 'o1' });
    const { result } = renderHook(() => useWalletCheckout('topup'));
    await act(() => result.current.startPayment());
    expect(result.current.phase).toBe('retry');
    await act(() => result.current.startPayment());
    expect(result.current.phase).toBe('done');
  });

  it('mock order completes via completeMockPayment', async () => {
    m.createRechargeOrder.mockResolvedValue({ ...order, mock: true });
    const { result } = renderHook(() => useWalletCheckout('topup'));
    await act(() => result.current.startPayment());
    expect(m.completeMockPayment).toHaveBeenCalledWith('o1');
    expect(m.open).not.toHaveBeenCalled();
    expect(result.current.phase).toBe('done');
  });

  it('not_supported opens the hosted link in a new tab and polls', async () => {
    m.createRechargeOrder.mockRejectedValue(Object.assign(new Error('x'), { code: 'not_supported' }));
    m.getHufRechargeLink.mockResolvedValue({ url: 'https://pay/x' });
    const spy = vi.spyOn(window, 'open').mockReturnValue(null);
    m.wait.mockResolvedValue({ risen: false, balanceUsd: 1 });
    const { result } = renderHook(() => useWalletCheckout('topup', { initialAmount: 10 }));
    await act(() => result.current.startPayment());
    expect(spy).toHaveBeenCalledWith('https://pay/x', '_blank', 'noopener');
    await waitFor(() => expect(result.current.phase).toBe('done'));
    expect(result.current.result).toEqual({ creditUsd: 10, delayed: true });
  });
});
