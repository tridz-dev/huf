// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const wallet = vi.hoisted(() => ({ value: { status: 'disconnected', balanceUsd: null } as Record<string, unknown> }));
vi.mock('../walletStore', () => ({ useHufWallet: () => wallet.value }));
vi.mock('../WalletSetupDialog', () => ({
  WalletSetupDialog: (p: { open: boolean; mode: string; initialAmount?: number }) =>
    p.open ? <div data-testid="dialog">{`${p.mode}:${p.initialAmount}`}</div> : null,
}));

import { WalletPromoCard } from '../WalletPromoCard';
import { WALLET_COPY, fmt } from '../walletCopy';

describe('WalletPromoCard', () => {
  beforeEach(() => {
    wallet.value = { status: 'disconnected', balanceUsd: null };
  });

  it('shows promo copy and opens setup dialog', () => {
    render(<WalletPromoCard variant="inline" />);
    expect(screen.getByText(WALLET_COPY.promo_title)).toBeTruthy();
    expect(screen.getByText(WALLET_COPY.promo_body)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: fmt('promo_cta', { amount: '$10' }) }));
    expect(screen.getByTestId('dialog').textContent).toBe('setup:10');
  });

  it('shows empty state and opens topup dialog', () => {
    wallet.value = { status: 'connected', balanceUsd: 0 };
    render(<WalletPromoCard variant="hero" />);
    expect(screen.getByText(WALLET_COPY.empty_title)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: fmt('empty_cta', { amount: '$10' }) }));
    expect(screen.getByTestId('dialog').textContent).toBe('topup:10');
  });

  it('renders nothing when funded', () => {
    wallet.value = { status: 'connected', balanceUsd: 5 };
    const { container } = render(<WalletPromoCard variant="inline" />);
    expect(container.firstChild).toBeNull();
  });

  it('forceState overrides a funded wallet', () => {
    wallet.value = { status: 'connected', balanceUsd: 5 };
    render(<WalletPromoCard variant="inline" forceState="empty" />);
    expect(screen.getByText(WALLET_COPY.empty_title)).toBeTruthy();
  });

  it('use own key callback, falls back to a new-tab link when absent', () => {
    const cb = vi.fn();
    const { unmount } = render(<WalletPromoCard variant="inline" onUseOwnKey={cb} />);
    fireEvent.click(screen.getByRole('button', { name: WALLET_COPY.use_own_key }));
    expect(cb).toHaveBeenCalledTimes(1);
    unmount();
    render(<WalletPromoCard variant="inline" />);
    expect(screen.getByText(WALLET_COPY.use_own_key).closest('a')?.getAttribute('href')).toBe('/providers?starter=');
  });
});
