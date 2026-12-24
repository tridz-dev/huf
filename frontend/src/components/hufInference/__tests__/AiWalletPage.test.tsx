// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AiWalletPage } from '@/pages/AiWalletPage';
import { WALLET_COPY } from '@/components/hufInference/walletCopy';
import { __resetWalletStore } from '@/components/hufInference/walletStore';

vi.mock('@/layouts/UnifiedLayout', () => ({ UnifiedLayout: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
const status = vi.fn();
vi.mock('@/services/hufInferenceApi', async (orig) => ({
  ...(await orig<typeof import('@/services/hufInferenceApi')>()),
  getConnectionStatus: () => status(),
  getHufUsage: () => usage(),
}));
const usage = vi.fn();

describe('AiWalletPage', () => {
  beforeEach(() => {
    __resetWalletStore();
    usage.mockResolvedValue([]);
  });

  it('shows the landing when not connected', async () => {
    status.mockResolvedValue({ connected: false, balance_usd: null });
    render(<MemoryRouter><AiWalletPage /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: WALLET_COPY.landing_cta })).toBeTruthy();
  });

  it('shows the dashboard when connected', async () => {
    status.mockResolvedValue({ connected: true, balance_usd: 9 });
    render(<MemoryRouter><AiWalletPage /></MemoryRouter>);
    expect(await screen.findByText('$9.00')).toBeTruthy();
    expect(screen.getByRole('button', { name: WALLET_COPY.recharge })).toBeTruthy();
  });

  it('labels unnamed usage as direct API and hides zero-cost unnamed rows', async () => {
    status.mockResolvedValue({ connected: true, balance_usd: 9 });
    const row = (key: string, micros: number) => ({ key, requests: 1, input_tokens: 1, output_tokens: 1, charge_usd_micros: micros, errors: 0, p50_latency_ms: 1 });
    usage.mockResolvedValue([row('Helper', 2_000_000), row('', 500_000), row('', 0)]);
    render(<MemoryRouter><AiWalletPage /></MemoryRouter>);
    expect(await screen.findByText('Helper')).toBeTruthy();
    expect(screen.getAllByText(WALLET_COPY.usage_other_agent)).toHaveLength(1);
    expect(screen.getByText('$0.50')).toBeTruthy();
  });

  it('drops a zero-cost unnamed usage row', async () => {
    status.mockResolvedValue({ connected: true, balance_usd: 9 });
    usage.mockResolvedValue([{ key: 'Helper', requests: 1, input_tokens: 1, output_tokens: 1, charge_usd_micros: 2_000_000, errors: 0, p50_latency_ms: 1 }, { key: '', requests: 1, input_tokens: 0, output_tokens: 0, charge_usd_micros: 0, errors: 0, p50_latency_ms: 1 }]);
    render(<MemoryRouter><AiWalletPage /></MemoryRouter>);
    expect(await screen.findByText('Helper')).toBeTruthy();
    expect(screen.queryByText(WALLET_COPY.usage_other_agent)).toBeNull();
  });
});
