// @vitest-environment jsdom
// Mutation-audit backfill (Track-Item: AUDIT-MUT-1): the picker value is the server's LiteLLM id,
// and falls back to the bare model name when an older server sends none.
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { FormProvider, useForm } from 'react-hook-form';
import { CREATE_SOURCE_DEFAULTS } from './createSourceHelpers';
import { SearchSetup } from './SearchSetup';

const providers = vi.hoisted(() => ({ models: [] as unknown[] }));
vi.mock('@/services/knowledge/embeddingApi', () => ({
  getEmbeddingOptions: () => Promise.resolve({ providers: [{ name: 'Google', label: 'Google' }], models: providers.models }),
}));
vi.mock('@/services/knowledgeApi', () => ({ getAdvancedConfigSchema: () => Promise.resolve([]) }));
vi.mock('@/services/knowledge/problemsApi', () => ({ testConnection: vi.fn() }));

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

describe('embedding model value', () => {
  it('falls back to the bare model name when the server sends no model_id', async () => {
    providers.models = [{ model_name: 'gemini-embedding-001', provider: 'Google' }];
    render(<Harness />);
    fireEvent.click(screen.getByTestId('search-mode-smart'));
    fireEvent.click(await screen.findByRole('combobox'));
    fireEvent.click(await screen.findByText('Google · gemini-embedding-001'));
    expect(formRef!.getValues('embedding_model')).toBe('gemini-embedding-001');
  });
});
