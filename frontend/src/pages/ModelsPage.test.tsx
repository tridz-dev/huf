// @vitest-environment jsdom
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const frappeState = vi.hoisted(() => ({
  providers: [{ name: 'test-provider', provider_name: 'Test Gateway', provider_brand: 'other' }],
  models: [] as Array<Record<string, unknown>>,
  createAttempts: [] as Array<Record<string, unknown>>,
  failNextCreate: true,
}));
const toastMocks = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), info: vi.fn() }));

vi.mock('@/lib/frappe-sdk', () => ({
  db: {
    getDocList: vi.fn(async (doctype: string) =>
      doctype === 'AI Provider' ? [...frappeState.providers] : [...frappeState.models],
    ),
    getDoc: vi.fn(async (doctype: string, name: string) => {
      if (doctype === 'DocType') {
        return { fields: [{ fieldname: 'modalities', options: 'Text\nVision' }] };
      }
      return frappeState.models.find((model) => model.name === name);
    }),
    createDoc: vi.fn(async (doctype: string, values: Record<string, unknown>) => {
      if (doctype !== 'AI Model') throw new Error(`Unexpected createDoc for ${doctype}`);
      frappeState.createAttempts.push({ ...values });
      if (frappeState.failNextCreate) {
        frappeState.failNextCreate = false;
        throw new Error('Model name already exists');
      }
      const model = { ...values, name: String(values.model_name) };
      frappeState.models.push(model);
      return model;
    }),
    updateDoc: vi.fn(),
    deleteDoc: vi.fn(),
  },
  call: {
    get: vi.fn(async () => ({ message: frappeState.models.length })),
    post: vi.fn(),
  },
}));

vi.mock('sonner', () => ({ toast: toastMocks }));

const externalFetch = vi.fn(() => {
  throw new Error('Unexpected external fetch in ModelsPage test');
});
const pointerMethodNames = [
  'hasPointerCapture',
  'setPointerCapture',
  'releasePointerCapture',
  'scrollIntoView',
] as const;
const originalPointerMethodDescriptors = new Map(
  pointerMethodNames.map((name) => [name, Object.getOwnPropertyDescriptor(Element.prototype, name)]),
);

import { PermissionsContext } from '@/contexts/PermissionsContext';
import { ModelsProvider } from '@/contexts/ModelsContext';
import { ModelsPage } from './ModelsPage';
import { toast } from 'sonner';

function ModelsSettingsHarness() {
  const [addModelKey, setAddModelKey] = useState(0);
  return (
    <MemoryRouter initialEntries={['/models']}>
      <PermissionsContext.Provider
        value={{
          hufRole: 'Huf Admin',
          capabilities: [],
          withheldCapabilities: [],
          docPermissions: {
            'AI Model': { create: true, write: true, delete: true },
          },
          isLoading: false,
          hasCapability: () => false,
          refresh: async () => undefined,
        }}
      >
        <ModelsProvider onAddModel={() => setAddModelKey((key) => key + 1)}>
          <ModelsPage addModelKey={addModelKey} />
        </ModelsProvider>
      </PermissionsContext.Provider>
    </MemoryRouter>
  );
}

describe('ModelsPage first-use create and retry', () => {
  beforeEach(() => {
    Object.assign(Element.prototype, {
      hasPointerCapture: () => false,
      setPointerCapture: () => {},
      releasePointerCapture: () => {},
      scrollIntoView: () => {},
    });
    vi.stubGlobal('fetch', externalFetch);
    externalFetch.mockClear();
    frappeState.providers = [
      { name: 'test-provider', provider_name: 'Test Gateway', provider_brand: 'other' },
    ];
    frappeState.models = [];
    frappeState.createAttempts = [];
    frappeState.failNextCreate = true;
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    for (const name of pointerMethodNames) {
      const descriptor = originalPointerMethodDescriptors.get(name);
      if (descriptor) {
        Object.defineProperty(Element.prototype, name, descriptor);
      } else {
        Reflect.deleteProperty(Element.prototype, name);
      }
    }
  });

  it('requires a provider, keeps the form after a duplicate-name rejection, then saves the corrected model', async () => {
    const user = userEvent.setup();
    render(<ModelsSettingsHarness />);

    const addButtons = await screen.findAllByRole('button', { name: 'Add model' });
    await user.click(addButtons[0]);
    const dialog = await screen.findByRole('dialog');
    await user.type(within(dialog).getByLabelText(/Model Name/), 'duplicate-chat-model');

    await user.click(within(dialog).getByRole('button', { name: 'Create' }));
    expect(toast.error).toHaveBeenCalledWith('Provider is required');
    expect(frappeState.createAttempts).toHaveLength(0);

    await user.click(within(dialog).getByRole('combobox', { name: /Provider/ }));
    await user.click(await screen.findByRole('option', { name: 'Test Gateway' }));

    await user.click(within(dialog).getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Failed to create model'));
    expect(frappeState.createAttempts).toHaveLength(1);
    expect(frappeState.models).toHaveLength(0);
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    const modelName = within(screen.getByRole('dialog')).getByLabelText(/Model Name/);
    await user.clear(modelName);
    await user.type(modelName, 'corrected-chat-model');
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Create' }));
    expect(await screen.findByText('corrected-chat-model')).toBeInTheDocument();
    expect(frappeState.createAttempts).toHaveLength(2);
    expect(frappeState.createAttempts).toStrictEqual([
      {
        model_name: 'duplicate-chat-model',
        provider: 'test-provider',
        price_source: 'Use provider default',
        modalities: '',
        price_source: 'Automatic',
        use_custom_pricing: 0,
        disable_ask_user: 0,
        disable_rich_elements: 0,
        disable_document_artifacts: 0,
      },
      {
        model_name: 'corrected-chat-model',
        provider: 'test-provider',
        price_source: 'Use provider default',
        modalities: '',
        price_source: 'Automatic',
        use_custom_pricing: 0,
        disable_ask_user: 0,
        disable_rich_elements: 0,
        disable_document_artifacts: 0,
      },
    ]);
    expect(frappeState.models).toHaveLength(1);
    expect(frappeState.models[0]).toMatchObject({
      name: 'corrected-chat-model',
      model_name: 'corrected-chat-model',
      provider: 'test-provider',
    });
    expect(toast.success).toHaveBeenCalledWith('Model created successfully');
    expect(externalFetch).not.toHaveBeenCalled();
  });
});
