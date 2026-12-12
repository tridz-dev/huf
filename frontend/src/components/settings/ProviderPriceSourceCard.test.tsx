// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ getPriceSourceContext: vi.fn() }));
vi.mock('@/services/billing/priceSourceApi', () => api);

import { ProviderPriceSourceCard } from './ProviderPriceSourceCard';

const context = (over = {}) => ({
  provider: 'OpenAI',
  setting: 'Use global default',
  global_default: 'LiteLLM',
  is_override: false,
  inherit: 3,
  override: 2,
  custom: 1,
  by_source: {},
  ...over,
});

describe('ProviderPriceSourceCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getPriceSourceContext.mockResolvedValue(context());
  });

  it('shows the inherit badge and copy, with counts', async () => {
    render(<ProviderPriceSourceCard value="Use global default" onChange={vi.fn()} providerName="OpenAI" />);
    expect(screen.getByText('Global default')).toBeTruthy();
    await waitFor(() =>
      expect(screen.getByText('Uses the global default: LiteLLM. Change it in Price settings.')).toBeTruthy(),
    );
    expect(screen.getByTestId('provider-price-counts').textContent).toBe(
      '3 models inherit this · 2 override it · 1 use custom rates',
    );
    expect(screen.queryByRole('button', { name: 'Use global default' })).toBeNull();
  });

  it('shows the override badge and a button that returns to the global default', async () => {
    const onChange = vi.fn();
    api.getPriceSourceContext.mockResolvedValue(context({ setting: 'genai-prices', is_override: true }));
    render(<ProviderPriceSourceCard value="genai-prices" onChange={onChange} providerName="OpenAI" />);
    expect(screen.getByText('Override')).toBeTruthy();
    await waitFor(() =>
      expect(
        screen.getByText('Overrides the global default (LiteLLM). Models that inherit use genai-prices.'),
      ).toBeTruthy(),
    );
    fireEvent.click(screen.getByRole('button', { name: 'Use global default' }));
    expect(onChange).toHaveBeenCalledWith('Use global default');
  });

  it('skips the counts for an unsaved provider', () => {
    render(<ProviderPriceSourceCard value="Use global default" onChange={vi.fn()} />);
    expect(api.getPriceSourceContext).not.toHaveBeenCalled();
    expect(screen.queryByTestId('provider-price-counts')).toBeNull();
  });
});
