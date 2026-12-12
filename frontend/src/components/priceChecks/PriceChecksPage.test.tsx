// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { PriceDiscrepancy } from '@/services/billing/priceChecksApi';

const api = vi.hoisted(() => ({
  listDiscrepancies: vi.fn(),
  acknowledgeDiscrepancies: vi.fn(),
  getPriceCheckSettings: vi.fn(),
}));
vi.mock('@/services/billing/priceChecksApi', () => api);
vi.mock('@/layouts/PageFrame', () => ({
  PageFrame: ({ title, actions, children }: { title: string; actions?: React.ReactNode; children: React.ReactNode }) => (
    <div>
      <h1>{title}</h1>
      {actions}
      {children}
    </div>
  ),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { PriceChecksPage } from './PriceChecksPage';

const row = (over: Partial<PriceDiscrepancy>): PriceDiscrepancy => ({
  name: 'a1',
  ai_model: 'gpt-x',
  field: 'input',
  active_source: 'litellm',
  active_rate: 1,
  other_source: 'genai_prices',
  other_rate: 2,
  diff_pct: 100,
  first_seen: '2026-12-01',
  last_seen: '2026-12-12',
  status: 'Open',
  resolved_on: null,
  acknowledged_by: null,
  active_zero: false,
  ...over,
});

describe('PriceChecksPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getPriceCheckSettings.mockResolvedValue({ price_check_enabled: 1, price_check_tolerance_pct: 5, price_check_tolerance_abs: 0.01, price_check_lookback_days: 30 });
    api.acknowledgeDiscrepancies.mockResolvedValue(['a1']);
  });

  it('acknowledges an open row and reloads', async () => {
    api.listDiscrepancies.mockResolvedValueOnce([row({})]).mockResolvedValueOnce([row({ status: 'Acknowledged' })]);
    render(
      <MemoryRouter>
        <PriceChecksPage />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByText('Acknowledge'));
    await waitFor(() => expect(api.acknowledgeDiscrepancies).toHaveBeenCalledWith(['a1']));
    await waitFor(() => expect(api.listDiscrepancies).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText('Acknowledge')).toBeNull());
  });

  it('shows "active price is 0" instead of a percentage', async () => {
    api.listDiscrepancies.mockResolvedValue([row({ active_zero: true, diff_pct: 99999, active_rate: 0 })]);
    render(
      <MemoryRouter>
        <PriceChecksPage />
      </MemoryRouter>,
    );
    expect(await screen.findByText('active price is 0')).toBeTruthy();
    expect(screen.queryByText(/99999/)).toBeNull();
  });

  it('shows the current settings read-only', async () => {
    api.listDiscrepancies.mockResolvedValue([]);
    render(
      <MemoryRouter>
        <PriceChecksPage />
      </MemoryRouter>,
    );
    expect((await screen.findByTestId('price-check-settings')).textContent).toContain('tolerance 5%');
  });
});
