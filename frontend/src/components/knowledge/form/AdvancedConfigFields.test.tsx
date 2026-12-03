// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { CREATE_SOURCE_DEFAULTS } from '../create/createSourceHelpers';
import { AdvancedConfigFields } from './AdvancedConfigFields';

vi.mock('@/services/knowledgeApi', () => ({
  getAdvancedConfigSchema: () =>
    Promise.resolve([
      { key: 'pinecone_api_key', label: 'API key', type: 'text', secret: true, default: '' },
      { key: 'nlist', label: 'Clusters', type: 'number', default: 100 },
      { key: 'hybrid_search', label: 'Hybrid', type: 'boolean', default: false },
      { key: 'alpha', label: 'Alpha', type: 'number', default: 0.5, min: 0, max: 1, visible_when: { hybrid_search: true } },
    ]),
}));

let latest: () => unknown = () => undefined;

function Harness({ saved = false }: { saved?: boolean }) {
  const form = useForm({
    defaultValues: saved
      ? { ...CREATE_SOURCE_DEFAULTS, advanced_config: { pinecone_api_key: '********' } }
      : CREATE_SOURCE_DEFAULTS,
  });
  latest = () => form.getValues('advanced_config');
  return (
    <FormProvider {...form}>
      <AdvancedConfigFields knowledgeType="pinecone" />
    </FormProvider>
  );
}

describe('AdvancedConfigFields', () => {
  it('masks secrets with a Show toggle', async () => {
    render(<Harness />);
    const input = (await screen.findByLabelText('API key')) as HTMLInputElement;
    expect(input.type).toBe('password');
    fireEvent.click(screen.getByRole('button', { name: 'Show' }));
    expect(input.type).toBe('text');
  });

  it('keeps a cleared number empty instead of snapping back, and offers Reset', async () => {
    render(<Harness />);
    const input = (await screen.findByLabelText('Clusters')) as HTMLInputElement;
    expect(input.value).toBe('100');
    fireEvent.change(input, { target: { value: '' } });
    expect(input.value).toBe('');
    fireEvent.change(input, { target: { value: '250' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Reset to 100' }));
    await waitFor(() => expect(input.value).toBe('100'));
  });

  it('shows visible_when fields once their condition is met', async () => {
    render(<Harness />);
    await screen.findByLabelText('Clusters');
    expect(screen.queryByLabelText('Alpha')).toBeNull();
    fireEvent.click(screen.getByRole('checkbox'));
    expect(await screen.findByLabelText('Alpha')).toBeTruthy();
  });

  it('never shows a saved secret, keeps it when untouched and replaces it when typed over', async () => {
    render(<Harness saved />);
    const input = (await screen.findByLabelText('API key')) as HTMLInputElement;
    expect(input.value).toBe('');
    expect(input.placeholder).toMatch(/saved/i);
    expect((latest() as Record<string, unknown>).pinecone_api_key).toBe('********');
    fireEvent.change(input, { target: { value: '' } });
    expect((latest() as Record<string, unknown>).pinecone_api_key).toBe('********');
    fireEvent.change(input, { target: { value: 'new-key' } });
    expect((latest() as Record<string, unknown>).pinecone_api_key).toBe('new-key');
  });

  it('lets fractional values through browser validation (alpha step, whole-number fields untouched)', async () => {
    render(<Harness />);
    const clusters = (await screen.findByLabelText('Clusters')) as HTMLInputElement;
    expect(clusters.step).toBe('');
    fireEvent.click(screen.getByRole('checkbox'));
    const alpha = (await screen.findByLabelText('Alpha')) as HTMLInputElement;
    expect(alpha.step).toBe('0.05');
    for (const v of ['0.5', '0.3', '0', '1']) {
      fireEvent.change(alpha, { target: { value: v } });
      expect(alpha.validity.stepMismatch).toBe(false);
    }
  });
});
