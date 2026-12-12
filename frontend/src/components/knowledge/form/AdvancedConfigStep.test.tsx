// @vitest-environment jsdom
// Mutation-audit backfill (Track-Item: AUDIT-MUT-1): the number-input step for every kind of default.
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { CREATE_SOURCE_DEFAULTS } from '../create/createSourceHelpers';
import { AdvancedConfigFields } from './AdvancedConfigFields';

vi.mock('@/services/knowledgeApi', () => ({
  getAdvancedConfigSchema: () =>
    Promise.resolve([
      { key: 'frac', label: 'Fraction', type: 'number', default: 0.3 },
      { key: 'whole', label: 'Whole', type: 'number', default: 100 },
      { key: 'bare', label: 'Bare', type: 'number' },
      { key: 'unit', label: 'Unit', type: 'number', default: 1, min: 0, max: 1 },
      { key: 'half', label: 'Half', type: 'number', min: 0, max: 0.5 },
      { key: 'wide', label: 'Wide', type: 'number', default: 0.25, min: 0, max: 10 },
      { key: 'big', label: 'Big', type: 'number', default: 5, min: 0, max: 100 },
    ]),
}));

function Harness() {
  const form = useForm({ defaultValues: CREATE_SOURCE_DEFAULTS });
  return (
    <FormProvider {...form}>
      <AdvancedConfigFields knowledgeType="pinecone" />
    </FormProvider>
  );
}

const step = async (label: string) => ((await screen.findByLabelText(label)) as HTMLInputElement).step;

describe('number input step', () => {
  it('0..1 ranges step by 0.05, whatever the default', async () => {
    render(<Harness />);
    expect(await step('Unit')).toBe('0.05');
    expect(await step('Half')).toBe('0.05');
  });
  it('a fractional default without a small max accepts any fraction', async () => {
    render(<Harness />);
    expect(await step('Fraction')).toBe('any');
    expect(await step('Wide')).toBe('any');
  });
  it('whole-number or default-less fields keep the browser default step', async () => {
    render(<Harness />);
    expect(await step('Whole')).toBe('');
    expect(await step('Bare')).toBe('');
    expect(await step('Big')).toBe('');
  });
});
