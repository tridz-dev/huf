// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ getGlobalPriceSettings: vi.fn(), setGlobalPriceSource: vi.fn() }));
vi.mock('@/services/billing/priceSourceApi', () => api);
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
// Radix Select is awkward in jsdom: expose a native select with the same change contract.
vi.mock('@/components/ui/select', () => ({
  Select: ({ value, onValueChange, children }: { value: string; onValueChange: (v: string) => void; children: React.ReactNode }) => (
    <select aria-label="Default price source" value={value} onChange={(e) => onValueChange(e.target.value)}>
      {children}
    </select>
  ),
  SelectTrigger: () => null,
  SelectValue: () => null,
  SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value }: { value: string }) => <option value={value}>{value}</option>,
}));

import { PriceSettingsCard } from './PriceSettingsCard';

const settings = (over = {}) => ({
  default: 'Automatic',
  choices: ['Automatic', 'genai-prices', 'models.dev', 'LiteLLM'],
  providers: [{ name: 'OpenAI', setting: 'genai-prices' }],
  counts: { models: 10, global: 7, provider: 2, model: 0, custom: 1 },
  ...over,
});

const renderCard = () =>
  render(
    <MemoryRouter>
      <PriceSettingsCard />
    </MemoryRouter>,
  );

describe('PriceSettingsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getGlobalPriceSettings.mockResolvedValue(settings());
    api.setGlobalPriceSource.mockResolvedValue(settings({ default: 'LiteLLM' }));
  });

  it('lists overriding providers with links and the counts', async () => {
    renderCard();
    const link = await screen.findByRole('link', { name: 'OpenAI' });
    expect(link.getAttribute('href')).toContain('/providers?configure=OpenAI');
    expect(screen.getByTestId('price-settings-counts').textContent).toContain('7 inherit the global default');
  });

  it('asks for confirmation before changing the default, then saves', async () => {
    renderCard();
    fireEvent.change(await screen.findByLabelText('Default price source'), { target: { value: 'LiteLLM' } });
    expect(
      await screen.findByText('Changes pricing for 7 models from future runs. Past runs keep their price.'),
    ).toBeTruthy();
    expect(api.setGlobalPriceSource).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Change default' }));
    await waitFor(() => expect(api.setGlobalPriceSource).toHaveBeenCalledWith('LiteLLM'));
  });

  it('keeps the default when the confirm step is cancelled', async () => {
    renderCard();
    fireEvent.change(await screen.findByLabelText('Default price source'), { target: { value: 'models.dev' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByText(/Past runs keep their price/)).toBeNull());
    expect(api.setGlobalPriceSource).not.toHaveBeenCalled();
  });
});
