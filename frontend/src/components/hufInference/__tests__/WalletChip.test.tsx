// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const wallet = vi.hoisted(() => ({ value: { status: 'connected', balanceUsd: 9 } as Record<string, unknown> }));
vi.mock('../walletStore', () => ({ useHufWallet: () => wallet.value }));

import { WalletChip } from '../WalletChip';

const show = () =>
  render(
    <MemoryRouter>
      <WalletChip />
    </MemoryRouter>,
  );

describe('WalletChip', () => {
  beforeEach(() => {
    wallet.value = { status: 'connected', balanceUsd: 9 };
  });

  it('renders nothing when disconnected', () => {
    wallet.value = { status: 'disconnected', balanceUsd: null };
    const { container } = show();
    expect(container.innerHTML).toBe("");
  });

  it('shows the balance and links to /ai', () => {
    show();
    const link = screen.getByRole('link', { name: 'HUF Wallet balance $9.00' });
    expect(link.getAttribute('href')).toBe('/ai');
    expect(link.textContent).toContain('$9.00');
    expect(screen.queryByText('Low balance')).toBeNull();
  });

  it('flags a low balance', () => {
    wallet.value = { status: 'connected', balanceUsd: 0.5 };
    show();
    expect(screen.getByText('Low balance')).toBeTruthy();
  });

  it('says Add credit, not Low balance, at zero', () => {
    wallet.value = { status: 'connected', balanceUsd: 0 };
    show();
    expect(screen.getByText('Add credit')).toBeTruthy();
    expect(screen.queryByText('Low balance')).toBeNull();
  });

  it('is visible below the sm breakpoint', () => {
    show();
    expect(screen.getByRole('link').className).not.toMatch(/(^|\s)hidden(\s|$)/);
  });
});
