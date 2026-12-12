// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { FormProvider, useForm } from 'react-hook-form';
import { CREATE_SOURCE_DEFAULTS, searchModeOf } from './createSourceHelpers';
import { SearchSetup } from './SearchSetup';

const providers = vi.hoisted(() => ({ list: [] as unknown[], models: [] as unknown[] }));
vi.mock('@/services/knowledge/embeddingApi', () => ({
  getEmbeddingOptions: () => Promise.resolve({ providers: providers.list, models: providers.models }),
}));
vi.mock('@/services/knowledgeApi', () => ({ getAdvancedConfigSchema: () => Promise.resolve([]) }));
const probe = vi.hoisted(() => vi.fn());
vi.mock('@/services/knowledge/problemsApi', () => ({ testConnection: probe }));

let formRef: ReturnType<typeof useForm> | null = null;
function Harness() {
  const form = useForm({ defaultValues: CREATE_SOURCE_DEFAULTS });
  formRef = form as never;
  return (
    <MemoryRouter>
      <FormProvider {...form}>
        <SearchSetup />
      </FormProvider>
    </MemoryRouter>
  );
}

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', RO);
Element.prototype.scrollIntoView = vi.fn();

describe('searchModeOf', () => {
  it('maps backends to the three choices', () => {
    expect(searchModeOf('sqlite_fts')).toBe('keyword');
    expect(searchModeOf('zvec')).toBe('smart');
    expect(searchModeOf('pinecone')).toBe('external');
  });
});

describe('SearchSetup', () => {
  beforeEach(() => {
    providers.list = [{ name: 'Google', label: 'Google' }];
    providers.models = [{ model_name: 'gemini-embedding-001', provider: 'Google', model_id: 'gemini/gemini-embedding-001' }, { model_name: 'gemini-flash', provider: 'Google', model_id: 'gemini/gemini-flash' }];
    probe.mockReset();
  });

  it('starts on keyword and shows no extra panel', () => {
    render(<Harness />);
    expect(screen.getByTestId('search-mode-keyword')).toHaveAttribute('aria-checked', 'true');
    expect(screen.queryByText('Embedding model')).toBeNull();
  });

  it('smart lists configured embedding models and detects the dimension', async () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId('search-mode-smart'));
    expect(formRef!.getValues('knowledge_type')).toBe('zvec');
    fireEvent.click(await screen.findByRole('combobox'));
    fireEvent.click(await screen.findByText('Google embeddings'));
    expect(formRef!.getValues('embedding_model')).toBe('gemini/gemini-embedding-001');
    expect(formRef!.getValues('vector_dimension')).toBe(3072);
    expect(await screen.findByTestId('dimension-note')).toHaveTextContent('Size set automatically for this model');
    expect(screen.getByTestId('dimension-note')).toHaveAttribute('title', '3072 dimensions');
  });

  it('warns inline when no provider is set up', async () => {
    providers.list = [];
    render(<Harness />);
    fireEvent.click(screen.getByTestId('search-mode-smart'));
    expect(await screen.findByTestId('no-provider-warning')).toHaveTextContent('Set up a provider');
  });

  it('external shows backend, and Test connection reports the result', async () => {
    probe.mockResolvedValue({ ok: true, ms: 42, message: '' });
    render(<Harness />);
    fireEvent.click(screen.getByTestId('search-mode-external'));
    expect(formRef!.getValues('knowledge_type')).toBe('chroma');
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Connected · 42 ms'));
  });

  it('shows a plain failure from the probe', async () => {
    probe.mockResolvedValue({ ok: false, ms: 5, message: 'Invalid API key or credentials.' });
    render(<Harness />);
    fireEvent.click(screen.getByTestId('search-mode-external'));
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Invalid API key or credentials.'));
  });
});

describe('SearchSetup radio keys', () => {
  it('Home and End move focus and selection, with a roving tab stop', () => {
    render(<Harness />);
    const radios = screen.getAllByRole('radio');
    const checked = () => radios.findIndex((r) => r.getAttribute('aria-checked') === 'true');
    expect(radios.filter((r) => r.tabIndex === 0)).toHaveLength(1);
    radios[checked()].focus();
    fireEvent.keyDown(radios[checked()], { key: 'End' });
    expect(checked()).toBe(2);
    expect(document.activeElement).toBe(radios[2]);
    fireEvent.keyDown(radios[2], { key: 'Home' });
    expect(checked()).toBe(0);
    expect(document.activeElement).toBe(radios[0]);
  });
});
