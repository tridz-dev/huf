// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const m = vi.hoisted(() => ({
  requestOtp: vi.fn(),
  verifyAndConnect: vi.fn(),
  createRechargeOrder: vi.fn(),
  completeMockPayment: vi.fn(),
  getHufRechargeLink: vi.fn(),
  getRechargeTerms: vi.fn(),
  open: vi.fn(),
  toast: vi.fn(),
}));
vi.mock('@/services/hufInferenceApi', () => ({
  requestOtp: m.requestOtp,
  verifyAndConnect: m.verifyAndConnect,
  createRechargeOrder: m.createRechargeOrder,
  completeMockPayment: m.completeMockPayment,
  getHufRechargeLink: m.getHufRechargeLink,
  getRechargeTerms: m.getRechargeTerms,
  hufInferenceErrorMessage: (e: Error) => e.message,
  microsToUsd: (n: number) => n / 1_000_000,
}));
vi.mock('@/lib/payments/razorpayCheckout', () => ({ openRazorpayCheckout: m.open }));
vi.mock('@/lib/toast', () => ({ toast: { success: m.toast } }));
vi.mock('../walletStore', () => ({
  getWalletState: () => ({ balanceUsd: 0 }),
  refreshWallet: vi.fn().mockResolvedValue(undefined),
  waitForBalanceAbove: vi.fn().mockResolvedValue({ risen: true, balanceUsd: 9 }),
}));

import { WalletSetupDialog } from '../WalletSetupDialog';
import { WALLET_COPY, fmt } from '../walletCopy';
import { resetRechargeTerms } from '../rechargeTerms';

const terms = { fee_bps: 500, fee_fixed_micros: 300_000, min_recharge_micros: 5_000_000, gst_bps: 1800, fx_inr_per_usd_micros: 85_590_000 };

const order = { order_id: 'o1', key_id: 'k', amount: 1000, currency: 'USD', credit_usd_micros: 10_000_000, fee_usd_micros: 800_000 };

beforeEach(() => {
  document.elementFromPoint = () => null;
  Object.values(m).forEach((f) => f.mockReset());
  resetRechargeTerms();
  m.getRechargeTerms.mockResolvedValue(terms);
  m.requestOtp.mockResolvedValue(undefined);
  m.verifyAndConnect.mockResolvedValue({ connected: true, models: 1 });
});

async function toCode(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText(WALLET_COPY.email_label), 'a@b.co');
  await user.click(screen.getByRole('button', { name: WALLET_COPY.continue }));
  await screen.findByText(WALLET_COPY.code_title, { selector: 'h2' });
}

describe('WalletSetupDialog', () => {
  it('shows receive line for $10 default', async () => {
    render(<WalletSetupDialog open onOpenChange={() => {}} mode="setup" />);
    expect(screen.getByText(fmt('receive_credit', { credit: '$10.00' }))).toBeTruthy();
    expect(await screen.findByText('Credit $10.00 + processing fee $0.80 = $10.80')).toBeTruthy();
    expect(screen.queryByText(/\$9/)).toBeNull();
  });

  it('hides the fee breakdown and GST note when the terms are unavailable', async () => {
    m.getRechargeTerms.mockResolvedValue(null);
    render(<WalletSetupDialog open onOpenChange={() => {}} mode="setup" />);
    await waitFor(() => expect(m.getRechargeTerms).toHaveBeenCalled());
    expect(screen.getByText(fmt('receive_credit', { credit: '$10.00' }))).toBeTruthy();
    expect(screen.queryByText(/processing fee/)).toBeNull();
    expect(screen.queryByText(/GST/)).toBeNull();
    expect(screen.queryByText(WALLET_COPY.fee_not_refunded)).toBeNull();
  });

  it('Other with 3 shows min error and disables Continue', async () => {
    const user = userEvent.setup();
    render(<WalletSetupDialog open onOpenChange={() => {}} mode="setup" />);
    await user.type(screen.getByLabelText(WALLET_COPY.email_label), 'a@b.co');
    await user.click(screen.getByRole('radio', { name: WALLET_COPY.amount_other }));
    await user.type(screen.getByRole('spinbutton'), '3');
    expect(screen.getByText(fmt('amount_min_error', { min: '$5' }))).toBeTruthy();
    expect((screen.getByRole('button', { name: WALLET_COPY.continue }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('setup happy path reaches onComplete with toast', async () => {
    const user = userEvent.setup();
    m.createRechargeOrder.mockResolvedValue(order);
    m.open.mockResolvedValue({ status: 'paid', paymentId: 'p', orderId: 'o1' });
    const onComplete = vi.fn();
    const onOpenChange = vi.fn();
    render(<WalletSetupDialog open onOpenChange={onOpenChange} mode="setup" onComplete={onComplete} />);
    await toCode(user);
    await user.type(screen.getByRole('textbox'), '123456');
    await waitFor(() => expect(onComplete).toHaveBeenCalledWith({ creditUsd: 10, delayed: false }));
    expect(m.toast).toHaveBeenCalledWith(fmt('toast_ready', { credit: '$10.00' }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('dismissed shows retry, second attempt succeeds', async () => {
    const user = userEvent.setup();
    m.createRechargeOrder.mockResolvedValue(order);
    m.open.mockResolvedValueOnce({ status: 'dismissed' }).mockResolvedValueOnce({ status: 'paid', paymentId: 'p', orderId: 'o1' });
    const onComplete = vi.fn();
    render(<WalletSetupDialog open onOpenChange={() => {}} mode="setup" onComplete={onComplete} />);
    await toCode(user);
    await user.type(screen.getByRole('textbox'), '123456');
    await user.click(await screen.findByRole('button', { name: WALLET_COPY.payment_retry_cta }));
    await waitFor(() => expect(onComplete).toHaveBeenCalled());
  });

  it('not_supported falls back to window.open', async () => {
    const user = userEvent.setup();
    m.createRechargeOrder.mockRejectedValue(Object.assign(new Error('x'), { code: 'not_supported' }));
    m.getHufRechargeLink.mockResolvedValue({ url: 'https://pay/x' });
    const spy = vi.spyOn(window, 'open').mockReturnValue(null);
    render(<WalletSetupDialog open onOpenChange={() => {}} mode="setup" />);
    await toCode(user);
    await user.type(screen.getByRole('textbox'), '123456');
    await waitFor(() => expect(spy).toHaveBeenCalledWith('https://pay/x', '_blank', 'noopener'));
  });

  it('mock order path skips Razorpay', async () => {
    const user = userEvent.setup();
    m.createRechargeOrder.mockResolvedValue({ ...order, mock: true });
    const onComplete = vi.fn();
    render(<WalletSetupDialog open onOpenChange={() => {}} mode="setup" onComplete={onComplete} />);
    await toCode(user);
    await user.type(screen.getByRole('textbox'), '123456');
    await waitFor(() => expect(onComplete).toHaveBeenCalled());
    expect(m.completeMockPayment).toHaveBeenCalledWith('o1');
    expect(m.open).not.toHaveBeenCalled();
  });

  it('topup skips the account step', async () => {
    const user = userEvent.setup();
    m.createRechargeOrder.mockResolvedValue(order);
    m.open.mockResolvedValue({ status: 'paid', paymentId: 'p', orderId: 'o1' });
    const onComplete = vi.fn();
    render(<WalletSetupDialog open onOpenChange={() => {}} mode="topup" onComplete={onComplete} />);
    expect(screen.queryByLabelText(WALLET_COPY.email_label)).toBeNull();
    expect(screen.queryByText(WALLET_COPY.step_account)).toBeNull();
    await user.click(screen.getByRole('button', { name: WALLET_COPY.topup_cta }));
    await waitFor(() => expect(onComplete).toHaveBeenCalled());
    expect(m.requestOtp).not.toHaveBeenCalled();
    expect(m.toast).toHaveBeenCalledWith(fmt('toast_topup', { credit: '$10.00' }));
  });
});
