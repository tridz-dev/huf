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
}));

describe('AiWalletPage', () => {
  beforeEach(() => __resetWalletStore());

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
});
