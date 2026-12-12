// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ getPriceSourceContext: vi.fn() }));
vi.mock('@/services/billing/priceSourceApi', () => api);
vi.mock('@/services/providerApi', () => ({ getEffectivePricing: vi.fn().mockResolvedValue(null) }));
vi.mock('@/components/settings/EffectivePricePanel', () => ({ EffectivePricePanel: () => null }));

import { ModelPricingSection, type PricingFormValues } from './ModelPricingSection';

const values = (price_source: PricingFormValues['price_source']): PricingFormValues => ({
  price_source,
  input_cost_per_1m_tokens: '',
  output_cost_per_1m_tokens: '',
  cached_input_cost_per_1m_tokens: '',
  cached_input_write_cost_per_1m_tokens: '',
});

const ctx = (setting: string) => ({ provider: 'OpenAI', setting, global_default: 'Automatic' });

describe('ModelPricingSection price source states', () => {
  beforeEach(() => vi.clearAllMocks());

  it('lists "Use provider default" as the first radio', () => {
    api.getPriceSourceContext.mockResolvedValue(ctx('Use global default'));
    render(<ModelPricingSection values={values('Use provider default')} onChange={vi.fn()} provider="OpenAI" />);
    expect(screen.getAllByRole('radio')[0].getAttribute('id')).toBe('price_source_inherit');
    expect(screen.getByLabelText('Use provider default').getAttribute('aria-checked')).toBe('true');
  });

  it('inherits from a provider override', async () => {
    api.getPriceSourceContext.mockResolvedValue(ctx('genai-prices'));
    render(<ModelPricingSection values={values('Use provider default')} onChange={vi.fn()} provider="OpenAI" />);
    await waitFor(() =>
      expect(screen.getByTestId('price-source-note').textContent).toBe(
        'Inherits from OpenAI: genai-prices (OpenAI override).',
      ),
    );
  });

  it('inherits the global default when the provider has no override', async () => {
    api.getPriceSourceContext.mockResolvedValue(ctx('Use global default'));
    render(<ModelPricingSection values={values('Use provider default')} onChange={vi.fn()} provider="OpenAI" />);
    await waitFor(() =>
      expect(screen.getByTestId('price-source-note').textContent).toBe(
        'Inherits the global default: Automatic (OpenAI has no override).',
      ),
    );
  });

  it('explains a model override', async () => {
    api.getPriceSourceContext.mockResolvedValue(ctx('genai-prices'));
    render(<ModelPricingSection values={values('LiteLLM')} onChange={vi.fn()} provider="OpenAI" />);
    await waitFor(() =>
      expect(screen.getByTestId('price-source-note').textContent).toBe(
        'Override: LiteLLM. Ignores OpenAI and the global default.',
      ),
    );
  });

  it('explains custom rates and shows the rate inputs', () => {
    api.getPriceSourceContext.mockResolvedValue(ctx('genai-prices'));
    render(<ModelPricingSection values={values('Custom')} onChange={vi.fn()} provider="OpenAI" />);
    expect(screen.getByTestId('price-source-note').textContent).toBe(
      'Custom rates. Provider and global price sources are ignored.',
    );
    expect(screen.getByLabelText('Input cost per 1M tokens (USD)')).toBeTruthy();
  });
});
