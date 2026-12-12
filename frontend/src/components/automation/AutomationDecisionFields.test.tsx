// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { DecisionSetupCard } from './AutomationDecisionFields';
import type { DecisionForm } from './useDecisionForm';

vi.mock('@/components/flow/forms/decision/PolicyPicker', () => ({
  PolicyPicker: ({ value, onChange }: { value: string; onChange: (v: string) => void }) => (
    <button data-testid="picker" onClick={() => onChange('triage')}>picker:{value}</button>
  ),
}));

const form = (over: Partial<DecisionForm> = {}) =>
  ({ policy: '', setPolicy: vi.fn(), stateTemplate: '', setStateTemplate: vi.fn(), outputField: '', setOutputField: vi.fn(),
    onFailure: 'Skip', setOnFailure: vi.fn(), fallbackValue: '', setFallbackValue: vi.fn(), ...over }) as unknown as DecisionForm;

describe('DecisionSetupCard', () => {
  it('uses the published-policy picker', () => {
    const f = form();
    render(<DecisionSetupCard automation={null} form={f} />);
    fireEvent.click(screen.getByTestId('picker'));
    expect(f.setPolicy).toHaveBeenCalledWith('triage');
  });
  it('shows the fallback value only for Set Fallback Value', () => {
    const { rerender } = render(<DecisionSetupCard automation={null} form={form()} />);
    expect(screen.queryByText('Fallback Value')).toBeNull();
    rerender(<DecisionSetupCard automation={null} form={form({ onFailure: 'Set Fallback Value' })} />);
    expect(screen.getByText('Fallback Value')).toBeTruthy();
  });
});
