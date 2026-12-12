// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { FormProvider, useForm } from 'react-hook-form';
import { CREATE_SOURCE_DEFAULTS } from '../create/createSourceHelpers';
import { AdvancedConfigFields } from './AdvancedConfigFields';
import { patternError } from './patternError';

const RULE =
  'Index names use lowercase letters, numbers and hyphens, up to 45 characters, and cannot start or end with a hyphen.';
const entry = { pattern: '^[a-z0-9]([a-z0-9-]{0,43}[a-z0-9])?$', pattern_message: RULE };

vi.mock('@/services/knowledgeApi', () => ({
  getAdvancedConfigSchema: () =>
    Promise.resolve([
      {
        key: 'pinecone_index_name',
        label: 'Index name',
        type: 'text',
        default: '',
        pattern: '^[a-z0-9]([a-z0-9-]{0,43}[a-z0-9])?$',
        pattern_message:
          'Index names use lowercase letters, numbers and hyphens, up to 45 characters, and cannot start or end with a hyphen.',
      },
    ]),
}));

describe('patternError', () => {
  it.each([['My_Index'], ['a'.repeat(46)], ['-bad'], ['bad-']])('rejects %s', (name) => {
    expect(patternError(entry, name)).toBe(RULE);
  });
  it.each([['my-index'], ['a'.repeat(45)], ['a'], ['idx-2']])('accepts %s', (name) => {
    expect(patternError(entry, name)).toBeNull();
  });
  it('stays quiet while empty', () => {
    expect(patternError(entry, '')).toBeNull();
  });
});

function Harness() {
  const form = useForm({ defaultValues: CREATE_SOURCE_DEFAULTS });
  return (
    <FormProvider {...form}>
      <AdvancedConfigFields knowledgeType="pinecone" />
    </FormProvider>
  );
}

describe('index name field', () => {
  it('shows the plain rule as the user types a bad name, and clears for a good one', async () => {
    render(<Harness />);
    const input = await waitFor(() => screen.getByLabelText('Index name'));
    fireEvent.change(input, { target: { value: 'My_Index' } });
    expect((await screen.findByRole('alert')).textContent).toBe(RULE);
    fireEvent.change(input, { target: { value: 'my-index' } });
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });
});
