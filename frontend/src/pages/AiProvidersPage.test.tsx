// @vitest-environment jsdom
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const frappeState = vi.hoisted(() => ({
  providers: [] as Array<Record<string, unknown>>,
  models: [] as Array<Record<string, unknown>>,
  endpointCalls: [] as Array<Record<string, unknown>>,
}));

vi.mock('@/lib/frappe-sdk', () => ({
  db: {
    getDocList: vi.fn(async (doctype: string) =>
      doctype === 'AI Provider' ? [...frappeState.providers] : [...frappeState.models],
    ),
    getDoc: vi.fn(async (_doctype: string, name: string) =>
      frappeState.providers.find((provider) => provider.name === name),
    ),
    createDoc: vi.fn(async (doctype: string, values: Record<string, unknown>) => {
      const provider = { ...values, name: String(values.provider_name) };
      if (doctype === 'AI Provider') frappeState.providers.push(provider);
      return provider;
    }),
    updateDoc: vi.fn(async (_doctype: string, name: string, values: Record<string, unknown>) => {
      const provider = frappeState.providers.find((item) => item.name === name);
      Object.assign(provider!, values);
      return provider;
    }),
    deleteDoc: vi.fn(),
  },
  call: {
    get: vi.fn(async () => ({ message: frappeState.providers.length })),
    post: vi.fn(async (method: string, payload: Record<string, unknown>) => {
      frappeState.endpointCalls.push({ method, ...payload });
      const reachable = payload.api_base_url === 'http://provider.test:8000/v1';
      return {
        message: {
          provider: {
            ok: reachable,
            error: reachable ? null : 'Connection refused',
          },
          models: [],
        },
      };
    }),
  },
}));

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));

const externalFetch = vi.fn(() => {
  throw new Error('Unexpected external fetch in provider UI test');
});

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

describe('AI provider endpoint setup recovery', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', externalFetch);
    externalFetch.mockClear();
    frappeState.providers = [];
    frappeState.models = [];
    frappeState.endpointCalls = [];
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('lets an admin correct a failed endpoint test and save the recovered provider settings', async () => {
    const user = userEvent.setup();
    render(<ProviderSettingsHarness />);

    await user.click(await screen.findByRole('button', { name: 'Add provider' }));
    await user.type(screen.getByLabelText(/Provider name/), 'Local Model Gateway');
    await user.click(screen.getByRole('checkbox', { name: /Is local LLM/ }));
    await user.type(screen.getByLabelText(/API Base URL/), 'http://provider.test:8000/incorrect');
    await user.click(screen.getByRole('button', { name: 'Create' }));

    expect(await screen.findByText('Local Model Gateway')).toBeInTheDocument();
    expect(frappeState.providers).toHaveLength(1);
    expect(frappeState.providers[0]).toMatchObject({
      provider_name: 'Local Model Gateway',
      is_local_llm: 1,
      api_base_url: 'http://provider.test:8000/incorrect',
      provider_brand: 'other',
    });

    await user.click(screen.getByTitle('Configure'));
    expect(await screen.findByRole('heading', { name: 'Configure Local Model Gateway' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Test Connection' }));
    expect(await screen.findByText('Endpoint unreachable')).toBeInTheDocument();
    expect(screen.getByText('Connection refused')).toBeInTheDocument();

    const baseUrl = screen.getByLabelText(/API Base URL/);
    await user.clear(baseUrl);
    await user.type(baseUrl, 'http://provider.test:8000/v1');
    await user.click(screen.getByRole('button', { name: 'Test Connection' }));
    expect(await screen.findByText('Endpoint reachable')).toBeInTheDocument();

    await waitFor(() => expect(frappeState.endpointCalls).toHaveLength(2));
    expect(frappeState.endpointCalls).toStrictEqual([
      {
        method: 'huf.ai.local_runtime.test_provider_connection',
        provider_name: 'Local Model Gateway',
        api_base_url: 'http://provider.test:8000/incorrect',
        provider_brand: 'other',
        is_local_llm: 1,
      },
      {
        method: 'huf.ai.local_runtime.test_provider_connection',
        provider_name: 'Local Model Gateway',
        api_base_url: 'http://provider.test:8000/v1',
        provider_brand: 'other',
        is_local_llm: 1,
      },
    ]);
    for (const payload of frappeState.endpointCalls) {
      expect(payload).not.toHaveProperty('api_key');
    }
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(frappeState.providers[0]).toMatchObject({
        provider_name: 'Local Model Gateway',
        is_local_llm: 1,
        api_base_url: 'http://provider.test:8000/v1',
        provider_brand: 'other',
      });
    });
    expect(screen.queryByRole('heading', { name: 'Configure Local Model Gateway' })).not.toBeInTheDocument();
    expect(externalFetch).not.toHaveBeenCalled();
  });
});
