// @vitest-environment jsdom
import '@testing-library/jest-dom/vitest';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import SetupWizardPage from './SetupWizardPage';
import type { SetupOverview } from '@/services/decision/decisionSetupApi';

const overview: SetupOverview = {
  entries: [
    {
      key: 'custom/openai-decisions', label: 'Custom endpoint (OpenAI Decisions)', vendor: 'Custom', family: 'Custom',
      adapter_id: 'structured_llm', wire_protocol: 'openai_decisions', default_base_url: null, endpoint_path: '/v1/decisions',
      provider_model_id: '', capabilities: {}, pricing: null, docs_url: null, needs: ['base_url', 'model_id'], auth: 'optional', source: 'builtin',
      provider_brand: 'other', provider_ready: false, providers: [],
    },
  ],
  transports: [
    { id: 'openai_decisions', label: 'OpenAI Decisions', default_endpoint_path: '/v1/decisions', available: true, unavailable_reason: null, config_fields: [] },
  ],
  backends: [
    { adapter_id: 'structured_llm', label: 'Structured Llm', source: 'builtin', local: false },
    { adapter_id: 'local_rules', label: 'Local Rules', source: 'builtin', local: true },
  ],
};

const api = vi.hoisted(() => ({ getSetupOverview: vi.fn(), setupGenericDeployment: vi.fn(), retestSetup: vi.fn() }));
vi.mock('@/services/decision/decisionSetupApi', () => api);
vi.mock('@/components/decision/RuntimeDisabledBanner', () => ({ RuntimeDisabledBanner: () => null }));
vi.mock('@/layouts/PageFrame', () => ({ PageFrame: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }));

const renderPage = () => render(<MemoryRouter><SetupWizardPage /></MemoryRouter>);

describe('SetupWizardPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getSetupOverview.mockResolvedValue(overview);
  });

  it('walks pick -> connect -> abilities -> review -> done for a custom endpoint', async () => {
    api.setupGenericDeployment.mockResolvedValue({
      decision_model: 'm', deployment: 'd', ai_model: 'a', provider: 'p', runtime_enabled: true,
      test: { status: 'success', latency_ms: 42, error_code: null, message: 'Connected. The model answered a test question.' },
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('radio', { name: /Custom endpoint \(OpenAI Decisions\)/ }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));

    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getAllByRole('alert').length).toBeGreaterThan(0);

    await user.type(screen.getByLabelText(/^Name/), 'Clef flash');
    await user.type(screen.getByLabelText(/^Model id/), 'clef-flash');
    await user.type(screen.getByLabelText(/^Web address/), 'https://api.example.test');
    await user.click(screen.getByRole('radio', { name: 'Use an API key' }));
    await user.type(screen.getByLabelText(/^API key/), 'secret');
    await user.click(screen.getByRole('button', { name: 'Continue' }));

    expect(await screen.findByText('What can this model answer?')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Continue' }));

    expect(screen.getByText(/Nothing is turned on until the test passes/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add model and test' }));

    await waitFor(() => expect(screen.getByText(/Connected\./)).toBeInTheDocument());
    const payload = api.setupGenericDeployment.mock.calls[0][0];
    expect(payload.catalog_key).toBe('custom/openai-decisions');
    expect(payload.api_key).toBe('secret');
    expect(payload.custom.provider_model_id).toBe('clef-flash');
  });

  it('blocks Continue until an optional-key endpoint chooses a key or no key, and sends no key for no-key', async () => {
    api.setupGenericDeployment.mockResolvedValue({
      decision_model: 'm', deployment: 'd', ai_model: 'a', provider: 'p', runtime_enabled: true,
      test: { status: 'success', latency_ms: 5, error_code: null, message: 'Connected.' },
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('radio', { name: /Custom endpoint \(OpenAI Decisions\)/ }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.type(screen.getByLabelText(/^Name/), 'Local vLLM');
    await user.type(screen.getByLabelText(/^Model id/), 'm1');
    await user.type(screen.getByLabelText(/^Web address/), 'http://localhost:8000');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.queryByText('What can this model answer?')).not.toBeInTheDocument();
    expect(screen.getByText('Choose: add an API key, or no key needed.')).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'No key needed (self-hosted)' }));
    expect(screen.queryByLabelText(/^API key/)).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getByText('No key. Huf sends none (self-hosted endpoint)')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add model and test' }));
    await waitFor(() => expect(api.setupGenericDeployment).toHaveBeenCalled());
    const payload = api.setupGenericDeployment.mock.calls.at(-1)![0];
    expect(payload.api_key).toBeUndefined();
    expect(payload.custom.auth_choice).toBe('none');
  });

  it('shows the kill switch guidance when the test was skipped', async () => {
    api.setupGenericDeployment.mockResolvedValue({
      decision_model: 'm', deployment: 'd', ai_model: 'a', provider: null, runtime_enabled: false,
      test: { status: 'skipped', latency_ms: 0, error_code: null, message: 'x' },
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('radio', { name: /Local Rules/ }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Add model and test' }));
    expect(await screen.findByText(/The Decision Runtime is off/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Open Agent Settings/ })).toBeInTheDocument();
  });

  it('shows a clear error block when the test fails', async () => {
    api.setupGenericDeployment.mockResolvedValue({
      decision_model: 'm', deployment: 'd', ai_model: 'a', provider: 'p', runtime_enabled: true,
      test: { status: 'failed', latency_ms: 9, error_code: 'DEPLOYMENT_UNAVAILABLE', message: 'Huf could not reach the model.' },
    });
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('radio', { name: /Local Rules/ }));
    for (let i = 0; i < 3; i += 1) await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Add model and test' }));
    expect(await screen.findByText('The connection test failed.')).toBeInTheDocument();
    expect(screen.getByText('Huf could not reach the model.')).toBeInTheDocument();
  });

  it('shows an empty state when the list cannot load', async () => {
    api.getSetupOverview.mockRejectedValue(new Error('no'));
    renderPage();
    expect(await screen.findByText('Could not load the model list')).toBeInTheDocument();
  });

  it('shows the server error inline and never claims a saved key that is not saved', async () => {
    api.setupGenericDeployment.mockRejectedValue(new Error('API Key is required for cloud providers'));
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('radio', { name: /Custom endpoint \(OpenAI Decisions\)/ }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.type(screen.getByLabelText(/^Name/), 'Clef flash');
    await user.type(screen.getByLabelText(/^Model id/), 'clef-flash');
    await user.type(screen.getByLabelText(/^Web address/), 'https://api.example.test');
    await user.click(screen.getByRole('radio', { name: 'Use an API key' }));
    await user.type(screen.getByLabelText(/^API key/), 'k');
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await user.click(screen.getByRole('button', { name: 'Continue' }));
    expect(screen.getByText('New key, saved encrypted on a new provider')).toBeInTheDocument();
    expect(screen.queryByText('Saved provider key')).not.toBeInTheDocument();
    expect(screen.getAllByText('OpenAI Decisions').length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: 'Add model and test' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('The model could not be saved.');
    expect(alert).toHaveTextContent('needs an API key');
  });

  it('uses a valid radiogroup, marks unverified notes and tells duplicate names apart', async () => {
    const twin = (key: string, id: string, extra: object = {}) => ({ ...overview.entries[0], key, label: 'Jev 1.13', provider_model_id: id, needs: [], ...extra });
    api.getSetupOverview.mockResolvedValue({
      ...overview,
      entries: [twin('a/one', 'jev-1.13-a', { notes: 'Self-hosted only.', enabled: false }), twin('b/two', 'jev-1.13-b')],
    });
    renderPage();
    expect(await screen.findByRole('radio', { name: /Jev 1\.13 \(jev-1\.13-a\)/ })).toBeInTheDocument();
    expect(screen.getByRole('radio', { name: /Jev 1\.13 \(jev-1\.13-b\)/ })).toBeInTheDocument();
    expect(screen.getByText(/Unverified note: Self-hosted only\./)).toBeInTheDocument();
    expect(screen.getByText('Not enabled')).toBeInTheDocument();
    expect(document.querySelectorAll('ul[role="radiogroup"], [role="radiogroup"] li').length).toBe(0);
  });
});
