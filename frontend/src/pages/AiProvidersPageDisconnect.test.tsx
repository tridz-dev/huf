// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const frappeState = vi.hoisted(() => ({
  providers: [] as Array<Record<string, unknown>>,
  models: [] as Array<Record<string, unknown>>,
  endpointCalls: [] as Array<Record<string, unknown>>,
}));

const hufApi = vi.hoisted(() => ({
  getConnectionStatus: vi.fn(),
  disconnect: vi.fn(),
}));

vi.mock('@/services/hufInferenceApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/services/hufInferenceApi')>()),
  getConnectionStatus: hufApi.getConnectionStatus,
  disconnect: hufApi.disconnect,
}));

vi.mock('@/components/hufInference/BalanceWidget', () => ({
  BalanceWidget: () => <span>Balance widget</span>,
}));

vi.mock('@/lib/frappe-sdk', () => ({
  db: {
    getDocList: vi.fn(async (doctype: string) =>
      doctype === 'AI Provider' ? [...frappeState.providers] : [...frappeState.models],
    ),
    getDoc: vi.fn(),
    createDoc: vi.fn(),
    updateDoc: vi.fn(),
    deleteDoc: vi.fn(),
  },
  call: { get: vi.fn(async () => ({ message: frappeState.providers.length })), post: vi.fn() },
}));

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));

import { PermissionsContext } from '@/contexts/PermissionsContext';
import { AiProvidersProvider } from '@/contexts/AiProvidersContext';
import { AiProvidersPage } from './AiProvidersPage';
import { WALLET_COPY } from '@/components/hufInference/walletCopy';

function ProviderSettingsHarness() {
  const [addProviderKey, setAddProviderKey] = useState(0);
  return (
    <MemoryRouter initialEntries={['/providers']}>
      <PermissionsContext.Provider
        value={{
          hufRole: 'Huf Admin',
          capabilities: [],
          withheldCapabilities: [],
          docPermissions: {
            'AI Provider': { create: true, write: true, delete: true },
          },
          isLoading: false,
          hasCapability: () => false,
          refresh: async () => undefined,
        }}
      >
        <AiProvidersProvider onAddProvider={() => setAddProviderKey((key) => key + 1)}>
          <AiProvidersPage addProviderKey={addProviderKey} />
        </AiProvidersProvider>
      </PermissionsContext.Provider>
    </MemoryRouter>
  );
}

describe('Own keys page and HUF Wallet', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    frappeState.providers = [{ name: 'HUF Inference', provider_name: 'HUF Inference', provider_brand: 'huf-inference' }];
    frappeState.models = [];
    hufApi.getConnectionStatus.mockResolvedValue({ connected: true, balance_usd: 1 });
    hufApi.disconnect.mockResolvedValue(undefined);
  });

  it('hides the HUF provider and links to /ai when the wallet is connected', async () => {
    frappeState.providers.push({ name: 'OpenAI', provider_name: 'OpenAI', provider_brand: 'openai' });
    render(<ProviderSettingsHarness />);

    expect(await screen.findByText('OpenAI')).toBeInTheDocument();
    expect(screen.queryByText('HUF Inference')).not.toBeInTheDocument();
    expect(screen.queryByText('Balance widget')).not.toBeInTheDocument();
    expect(await screen.findByText(/HUF Wallet is connected/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Manage it in AI.' })).toHaveAttribute('href', '/ai');
    expect(screen.queryByText(WALLET_COPY.own_keys_callout)).not.toBeInTheDocument();
  });

  it('shows the wallet callout and opens setup when not connected', async () => {
    hufApi.getConnectionStatus.mockResolvedValue({ connected: false, balance_usd: null });
    const user = userEvent.setup();
    render(<ProviderSettingsHarness />);

    expect(await screen.findByText(WALLET_COPY.own_keys_callout)).toBeInTheDocument();
    expect(screen.queryByText(/HUF Wallet is connected/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: WALLET_COPY.own_keys_try }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });
});
