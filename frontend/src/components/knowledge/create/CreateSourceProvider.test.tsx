// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { useFormContext } from 'react-hook-form';
import { NO_PROVIDER_MESSAGE, embeddingProviderProblem } from './createSourceHelpers';
import { CreateSourceDialog } from './CreateSourceDialog';

vi.mock('@/services/knowledgeApi', () => ({ createKnowledgeSource: vi.fn() }));
vi.mock('@/services/knowledge/libraryApi', () => ({ knowledgeSourceNameExists: () => Promise.resolve(false) }));
vi.mock('@/services/agentApi', () => ({ linkKnowledgeToAgent: vi.fn() }));
vi.mock('../import/AddContentDialog', () => ({ AddContentDialog: () => null }));
vi.mock('./CreateTestStep', () => ({ CreateTestStep: () => null }));
vi.mock('./CreateAttachStep', () => ({ CreateAttachStep: () => null }));
vi.mock('./CreateSourceStepName', () => ({
  CreateSourceStepName: () => {
    const { setValue } = useFormContext();
    return <button type="button" onClick={() => setValue('source_name', 'Docs', { shouldValidate: true })}>set-name</button>;
  },
  CreateSourceStepSearch: () => {
    const { setValue } = useFormContext();
    return (
      <>
        <button type="button" onClick={() => { setValue('knowledge_type', 'sqlite_hybrid'); setValue('embedding_model', 'gemini-embedding-001'); }}>set-model</button>
        <button type="button" onClick={() => setValue('embedding_provider', 'Google')}>set-provider</button>
      </>
    );
  },
}));

describe('embeddingProviderProblem', () => {
  it('asks for a provider only for Smart search with a model', () => {
    expect(embeddingProviderProblem('sqlite_hybrid', 'm', '')).toBe(NO_PROVIDER_MESSAGE);
    expect(embeddingProviderProblem('sqlite_hybrid', 'm', 'Google')).toBeNull();
    expect(embeddingProviderProblem('sqlite_fts', 'm', '')).toBeNull();
    expect(embeddingProviderProblem('sqlite_hybrid', '', '')).toBeNull();
    expect(embeddingProviderProblem('sqlite_hybrid', 'ollama/nomic-embed-text', '')).toBeNull();
  });
});

describe('Create wizard', () => {
  it('disables Create until an AI provider is chosen', async () => {
    render(<MemoryRouter><CreateSourceDialog open onOpenChange={() => {}} /></MemoryRouter>);
    fireEvent.click(screen.getByText('set-name'));
    fireEvent.click(await screen.findByRole('button', { name: 'Continue' }));
    fireEvent.click(await screen.findByText('set-model'));
    const create = await screen.findByRole('button', { name: 'Create and add content' });
    expect(create).toBeDisabled();
    expect(await screen.findByText(NO_PROVIDER_MESSAGE)).toBeTruthy();
    fireEvent.click(screen.getByText('set-provider'));
    expect(await screen.findByRole('button', { name: 'Create and add content' })).toBeEnabled();
  });
});
