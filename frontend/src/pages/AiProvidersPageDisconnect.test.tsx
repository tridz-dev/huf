// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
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

describe('HUF Inference disconnect', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    frappeState.providers = [{ name: 'HUF Inference', provider_name: 'HUF Inference', provider_brand: 'huf-inference' }];
    frappeState.models = [];
    hufApi.getConnectionStatus.mockResolvedValue({ connected: true, balance_usd: 1 });
    hufApi.disconnect.mockResolvedValue(undefined);
  });

  it('disconnects from the provider card menu and drops the balance chip', async () => {
    const user = userEvent.setup();
    render(<ProviderSettingsHarness />);

    expect(await screen.findByText('Balance widget')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'More actions' }));
    await user.click(await screen.findByRole('menuitem', { name: /Disconnect/ }));

    await waitFor(() => expect(hufApi.disconnect).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByText('Balance widget')).not.toBeInTheDocument());
  });

  it('offers no disconnect when HUF Inference is not connected', async () => {
    hufApi.getConnectionStatus.mockResolvedValue({ connected: false, balance_usd: null });
    const user = userEvent.setup();
    render(<ProviderSettingsHarness />);

    await user.click(await screen.findByRole('button', { name: 'More actions' }));
    expect(screen.queryByRole('menuitem', { name: /Disconnect/ })).not.toBeInTheDocument();
  });
});
