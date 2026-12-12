// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { useForm, FormProvider } from 'react-hook-form';
import { describe, expect, it, vi } from 'vitest';
import { IngestionDecisionCard } from './IngestionDecisionCard';

vi.mock('@/components/flow/forms/decision/PolicyPicker', () => ({
  PolicyPicker: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <button data-testid="picker" onClick={() => onChange('tagger')}>picker:{value}</button>
  ),
}));

let formRef: ReturnType<typeof useForm> | null = null;
function Harness({ defaults }: { defaults: Record<string, unknown> }) {
  const form = useForm({ defaultValues: defaults });
  formRef = form;
  return (
    <FormProvider {...form}>
      {/* eslint-disable-next-line @typescript-eslint/no-explicit-any */}
      <IngestionDecisionCard form={form as any} />
    </FormProvider>
  );
}

describe('IngestionDecisionCard', () => {
  it('hides mode until a policy is chosen, then starts in Shadow', () => {
    render(<Harness defaults={{ ingestion_decision_policy: '', ingestion_decision_mode: 'Off' }} />);
    expect(screen.queryByText('Decision Mode')).toBeNull();
    fireEvent.click(screen.getByTestId('picker'));
    expect(formRef!.getValues('ingestion_decision_policy')).toBe('tagger');
    expect(formRef!.getValues('ingestion_decision_mode')).toBe('Shadow');
    expect(screen.getByText('Decision Mode')).toBeTruthy();
  });

  it('keeps an existing Enforce mode when the policy changes', () => {
    render(<Harness defaults={{ ingestion_decision_policy: 'old', ingestion_decision_mode: 'Enforce' }} />);
    fireEvent.click(screen.getByTestId('picker'));
    expect(formRef!.getValues('ingestion_decision_mode')).toBe('Enforce');
    expect(screen.getByText('Tag Field')).toBeTruthy();
  });
});
