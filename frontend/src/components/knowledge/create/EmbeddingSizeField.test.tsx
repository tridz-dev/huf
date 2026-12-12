// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { CREATE_SOURCE_DEFAULTS, buildCreatePayload, embeddingSizeProblem } from './createSourceHelpers';
import { EmbeddingSizeField } from './EmbeddingSizeField';

let formRef: ReturnType<typeof useForm> | null = null;
function Harness({ model }: { model: string }) {
  const form = useForm({ defaultValues: { ...CREATE_SOURCE_DEFAULTS, embedding_model: model, vector_dimension: 3072 } });
  formRef = form as never;
  return (
    <FormProvider {...form}>
      <EmbeddingSizeField />
    </FormProvider>
  );
}

describe('EmbeddingSizeField', () => {
  it('makes the vector dimension follow the chosen size and back to the model default', () => {
    render(<Harness model="gemini/gemini-embedding-001" />);
    const input = screen.getByLabelText(/Embedding size/);
    fireEvent.change(input, { target: { value: '768' } });
    expect(formRef!.getValues('embedding_dimensions')).toBe(768);
    expect(formRef!.getValues('vector_dimension')).toBe(768);
    fireEvent.change(input, { target: { value: '' } });
    expect(formRef!.getValues('embedding_dimensions')).toBeUndefined();
    expect(formRef!.getValues('vector_dimension')).toBe(3072);
  });

  it('is disabled and explains it for a model that has a fixed size', () => {
    render(<Harness model="openai/text-embedding-ada-002" />);
    expect(screen.getByLabelText(/Embedding size/)).toBeDisabled();
    expect(screen.getByTestId('embedding-size-note')).toHaveTextContent('fixed size');
  });

  it('warns when a size is set on an unsupported model', () => {
    expect(embeddingSizeProblem('openai/text-embedding-ada-002', 512)).toMatch(/does not support/);
    expect(embeddingSizeProblem('gemini/gemini-embedding-001', 512)).toBeNull();
  });

  it('sends 0 (model default) when empty and the size when set', () => {
    expect(buildCreatePayload({ ...CREATE_SOURCE_DEFAULTS, source_name: 'a' }).embedding_dimensions).toBe(0);
    expect(buildCreatePayload({ ...CREATE_SOURCE_DEFAULTS, source_name: 'a', embedding_dimensions: 768 }).embedding_dimensions).toBe(768);
  });
});
