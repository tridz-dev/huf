// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const api = vi.hoisted(() => ({
  getHufBalance: vi.fn(),
  getHufRechargeLink: vi.fn(),
  getHufUsage: vi.fn(),
}));
vi.mock('@/services/hufInferenceAccountApi', async (orig) => ({
  ...(await orig<typeof import('@/services/hufInferenceAccountApi')>()),
  ...api,
}));

import { BalanceWidget } from '../BalanceWidget';
import HufInferenceUsagePage from '@/pages/HufInferenceUsagePage';

const bal = (usd: number) => ({
  balance_usd_micros: usd * 1_000_000,
  reserved_usd_micros: 0,
  currency: 'USD',
  low_balance_threshold: 2_000_000,
});

describe('BalanceWidget', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getHufRechargeLink.mockResolvedValue({ url: 'https://pay.example/r' });
  });

  it('shows the balance without a low-balance flag', async () => {
    api.getHufBalance.mockResolvedValue(bal(12.5));
    render(<BalanceWidget />);
    expect(await screen.findByText('$12.50')).toBeInTheDocument();
    expect(screen.queryByText('Low balance')).not.toBeInTheDocument();
  });

  it('shows the low-balance state under $2 with a one-click Recharge $10', async () => {
    api.getHufBalance.mockResolvedValue(bal(1.2));
    render(<BalanceWidget />);
    expect(await screen.findByText('Low balance')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Recharge $10' })).toBeInTheDocument();
  });

  it('opens the recharge link in a new tab', async () => {
    api.getHufBalance.mockResolvedValue(bal(1.2));
    const open = vi.spyOn(window, 'open').mockReturnValue(null);
    render(<BalanceWidget />);
    await userEvent.click(await screen.findByRole('button', { name: 'Recharge $10' }));
    await waitFor(() => expect(api.getHufRechargeLink).toHaveBeenCalledWith(10));
    expect(open).toHaveBeenCalledWith('https://pay.example/r', '_blank', 'noopener,noreferrer');
  });

  it('recharges the chosen preset amount', async () => {
    api.getHufBalance.mockResolvedValue(bal(20));
    vi.spyOn(window, 'open').mockReturnValue(null);
    render(<BalanceWidget />);
    await userEvent.click(await screen.findByRole('button', { name: 'Recharge' }));
    await userEvent.click(screen.getByRole('radio', { name: /\$25/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Recharge $25' }));
    await waitFor(() => expect(api.getHufRechargeLink).toHaveBeenCalledWith(25));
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
