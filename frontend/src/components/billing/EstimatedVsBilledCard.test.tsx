// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ getBillingReconciliation: vi.fn() }));
vi.mock('@/services/billing/billingApi', () => api);
vi.mock('@/contexts/PermissionsContext', () => ({ useIsHufAdmin: () => true }));

import { EstimatedVsBilledCard, formatVariancePct, varianceExceeds } from './EstimatedVsBilledCard';

const account = { name: 'acc', provider: 'OpenAI', billing_api: 'OpenAI Costs', enabled: 1, last_synced_at: '2026-12-12 03:00:00', last_sync_status: 'OK', last_sync_error: null };

const wrap = () =>
  render(
    <MemoryRouter>
      <EstimatedVsBilledCard />
    </MemoryRouter>,
  );

describe('EstimatedVsBilledCard', () => {
  beforeEach(() => vi.clearAllMocks());

  it('is hidden when reconciliation is disabled', async () => {
    api.getBillingReconciliation.mockResolvedValue({ enabled: false, accounts: [] });
    const { container } = wrap();
    await waitFor(() => expect(api.getBillingReconciliation).toHaveBeenCalled());
    await waitFor(() => expect(container.querySelector('[data-testid="estimated-vs-billed"]')).toBeNull());
    expect(container.textContent).toBe('');
  });

  it('shows totals, variance and the coverage caveats', async () => {
    api.getBillingReconciliation.mockResolvedValue({
      enabled: true,
      accounts: [account],
      rows: [{ date: null, model: 'gpt-x', estimated_net: 8, estimated_list: 10, billed: 10, runs: 5, mapped: 1, variance: 2, variance_pct: 20 }],
      totals: { estimated_net: 8, estimated_list: 10, billed: 10, variance: 2, variance_pct: 20 },
      coverage: { billed_mapped_share: 0.9, estimated_in_synced_days_share: 1, synced_days: 3, unmapped_models: [{ model: 'other', billed: 1 }] },
      calibration: [{ model: 'gpt-x', percent: 20, direction: 'under', days: 14, message: 'Estimated is 20% under billed for gpt-x over 14 days.' }],
      from_date: '2026-11-12',
      to_date: '2026-12-12',
      group_by: 'model',
      truncated: false,
    });
    wrap();
    expect(await screen.findByTestId('estimated-vs-billed')).toBeTruthy();
    const text = screen.getByTestId('estimated-vs-billed').textContent ?? '';
    expect(text).toContain('+20%');
    expect(text).toContain('Billed data lags up to 24h');
    expect(text).toContain('non-Huf traffic');
    expect(text).toContain('Estimated is 20% under billed for gpt-x');
    expect(text).toContain('Last synced 2026-12-12 03:00:00');
  });

  it('explains how to add an account when none exists', async () => {
    api.getBillingReconciliation.mockResolvedValue({
      enabled: true, accounts: [], rows: [],
      totals: { estimated_net: 0, estimated_list: 0, billed: 0, variance: 0, variance_pct: null },
      coverage: { billed_mapped_share: null, estimated_in_synced_days_share: null, synced_days: 0, unmapped_models: [] },
      calibration: [], from_date: 'a', to_date: 'b', group_by: 'model', truncated: false,
    });
    wrap();
    expect((await screen.findByTestId('estimated-vs-billed')).textContent).toContain('No billing account yet');
  });

  it('flags variance over the threshold', () => {
    expect(varianceExceeds(12)).toBe(true);
    expect(varianceExceeds(-3)).toBe(false);
    expect(varianceExceeds(null)).toBe(false);
    expect(formatVariancePct(null)).toBe('—');
  });
});
