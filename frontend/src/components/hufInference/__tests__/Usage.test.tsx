// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({
  getHufBalance: vi.fn(),
  getHufUsage: vi.fn(),
}));
vi.mock('@/services/hufInferenceApi', async (orig) => ({
  ...(await orig<typeof import('@/services/hufInferenceApi')>()),
  ...api,
}));

vi.mock('../WalletSetupDialog', () => ({
  WalletSetupDialog: (p: { open: boolean; mode: string; initialAmount?: number }) =>
    p.open ? <div role="dialog">wallet dialog {p.mode} {p.initialAmount}</div> : null,
}));
vi.mock('../walletStore', () => ({
  useHufWallet: () => ({ status: 'connected', balanceUsd: wallet.usd, loading: false, refresh: vi.fn() }),
}));

import { BalanceWidget } from '../BalanceWidget';
import HufInferenceUsagePage from '@/pages/HufInferenceUsagePage';

const wallet = vi.hoisted(() => ({ usd: 12.5 }));

const bal = (usd: number) => ({
  balance_usd_micros: usd * 1_000_000,
  reserved_usd_micros: 0,
  currency: 'USD',
  low_balance_threshold: 2_000_000,
});

describe('BalanceWidget', () => {
  it('shows the balance without a low-balance flag', () => {
    wallet.usd = 12.5;
    render(<BalanceWidget />);
    expect(screen.getByText('$12.50')).toBeInTheDocument();
    expect(screen.queryByText('Low balance')).not.toBeInTheDocument();
  });

  it('shows the low-balance state under $2', () => {
    wallet.usd = 1.2;
    render(<BalanceWidget compact />);
    expect(screen.getByText('Low balance')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Recharge' })).toBeInTheDocument();
  });

  it('opens the top-up dialog instead of a new tab', async () => {
    wallet.usd = 1.2;
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    render(<BalanceWidget />);
    await userEvent.click(screen.getByRole('button', { name: 'Recharge' }));
    expect(screen.getByRole('dialog').textContent).toContain('wallet dialog topup 10');
    expect(open).not.toHaveBeenCalled();
  });
});

describe('HufInferenceUsagePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getHufBalance.mockResolvedValue(bal(5));
    api.getHufUsage.mockResolvedValue([
      { key: 'anthropic/sonnet', requests: 3, input_tokens: 100, output_tokens: 50, charge_usd_micros: 4000, errors: 1, p50_latency_ms: 200 },
    ]);
  });

  it('defaults to group by model and renders rows', async () => {
    render(<HufInferenceUsagePage />);
    expect(await screen.findByText('anthropic/sonnet')).toBeInTheDocument();
    expect(api.getHufUsage).toHaveBeenCalledWith(expect.objectContaining({ groupBy: 'model' }));
    expect(screen.getByText('$0.0040')).toBeInTheDocument();
  });

  it.each([['Agent', 'agent'], ['Run', 'run'], ['Day', 'day']])('groups by %s', async (label, group) => {
    render(<HufInferenceUsagePage />);
    await screen.findByText('anthropic/sonnet');
    await userEvent.click(screen.getByRole('tab', { name: label }));
    await waitFor(() =>
      expect(api.getHufUsage).toHaveBeenLastCalledWith(expect.objectContaining({ groupBy: group }))
    );
  });

  it('shows an empty state', async () => {
    api.getHufUsage.mockResolvedValue([]);
    render(<HufInferenceUsagePage />);
    expect(await screen.findByText('No usage yet')).toBeInTheDocument();
  });
});
