// @vitest-environment jsdom
// Added by the mutation audit (Track-Item: AUDIT-MUT-4). Each block names the mutant it kills.
import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { FormProvider, useForm } from 'react-hook-form';
import { CREATE_SOURCE_DEFAULTS, supportsEmbeddingSize } from './createSourceHelpers';
import { EmbeddingSizeField } from './EmbeddingSizeField';
import { EmbeddingModelPicker } from './EmbeddingModelPicker';
import { knowledgeSourceFormSchema } from '../types';

vi.mock('@/services/knowledge/embeddingApi', () => ({
  getEmbeddingOptions: () => Promise.resolve({ providers: [{ name: 'Google', label: 'Google' }], models: [{ model_name: 'gemini-embedding-001', provider: 'Google', model_id: 'gemini/gemini-embedding-001' }] }),
}));
vi.mock('@/services/knowledgeApi', () => ({ getAdvancedConfigSchema: () => Promise.resolve([]) }));
vi.mock('@/services/knowledge/problemsApi', () => ({ testConnection: vi.fn() }));
globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView = vi.fn();

const src = (p: string) => readFileSync(`${process.cwd()}/src/${p}`, 'utf8');

function Host({ model, size, children }: { model: string; size?: number; children: React.ReactNode }) {
  const form = useForm({ defaultValues: { ...CREATE_SOURCE_DEFAULTS, embedding_model: model, embedding_dimensions: size, vector_dimension: 3072 } });
  return <MemoryRouter><FormProvider {...form}>{children}</FormProvider></MemoryRouter>;
}

describe('EmbeddingSizeField states', () => {
  it('renders nothing before a model is chosen', () => {
    render(<Host model=""><EmbeddingSizeField /></Host>);
    expect(screen.queryByTestId('embedding-size')).toBeNull();
  });
  it('explains the benefit on a model that supports it, with a Model default placeholder', () => {
    render(<Host model="gemini/gemini-embedding-001"><EmbeddingSizeField /></Host>);
    expect(screen.getByTestId('embedding-size-note')).toHaveTextContent('smaller size searches faster');
    expect(screen.getByPlaceholderText('Model default')).toBeTruthy();
  });
  it('announces a stored size the model cannot honour as an alert', () => {
    render(<Host model="openai/text-embedding-ada-002" size={512}><EmbeddingSizeField /></Host>);
    expect(screen.getByRole('alert')).toHaveTextContent('does not support a custom embedding size');
    expect(screen.getByLabelText(/Embedding size/)).not.toBeDisabled();
  });
  it('matches model names case-insensitively', () => {
    expect(supportsEmbeddingSize('OpenAI/Text-Embedding-3-Small')).toBe(true);
    expect(supportsEmbeddingSize('Gemini/Gemini-Embedding-001')).toBe(true);
  });
});

describe('the field is part of the create flow', () => {
  it('the model picker shows it once a model is chosen', async () => {
    render(<Host model="gemini/gemini-embedding-001"><EmbeddingModelPicker /></Host>);
    expect(await screen.findByTestId('embedding-size')).toBeTruthy();
  });
});

describe('form schema', () => {
  const field = knowledgeSourceFormSchema.shape.embedding_dimensions;
  it('accepts empty and positive whole sizes only', () => {
    expect(field.safeParse(undefined).success).toBe(true);
    expect(field.safeParse(768).success).toBe(true);
    for (const bad of [0, -1, 1.5]) expect(field.safeParse(bad).success, String(bad)).toBe(false);
  });
});

// Static contract checks for wiring that needs the full page, router and data layer to mount.
describe('size is wired through the edit form and the source header', () => {
  it('the general tab renders the field', () => {
    expect(src('components/knowledge/GeneralTab.tsx')).toMatch(/<EmbeddingSizeField \/>/);
  });
  it('the source view passes the search note to the frame', () => {
    expect(src('components/knowledge/KnowledgeSourceView.tsx')).toMatch(/searchNote=\{source\.search_note\}/);
  });
  it('the edit page loads the stored size and saves 0 for empty', () => {
    const page = src('pages/KnowledgeSourceFormPage.tsx');
    expect(page).toMatch(/embedding_dimensions: doc\.embedding_dimensions \|\| undefined/);
    expect(page).toMatch(/embedding_dimensions: values\.embedding_dimensions \?\? 0/);
  });
});
