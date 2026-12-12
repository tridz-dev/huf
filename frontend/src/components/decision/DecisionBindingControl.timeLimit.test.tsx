// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { DecisionBindingControl, parseTimeLimit, type AgentDecisionBindingRow } from './DecisionBindingControl';

vi.mock('@/lib/frappe-sdk', async (orig) => ({
  ...(await orig<typeof import('@/lib/frappe-sdk')>()),
  db: { getDocList: vi.fn().mockResolvedValue([{ name: 'triage' }]) },
}));

const row = (latency?: number): AgentDecisionBindingRow => ({
  surface: 'Tool Selection', policy: 'triage', mode: 'Enforce', enabled: 1, latency_budget_ms: latency,
});

describe('binding time limit', () => {
  it('parses blank as "use the default" and rejects 0, negatives and fractions', () => {
    expect(parseTimeLimit('')).toEqual({ value: undefined, error: null });
    expect(parseTimeLimit('2000')).toEqual({ value: 2000, error: null });
    for (const bad of ['0', '-5', '1.5', 'abc']) expect(parseTimeLimit(bad).error).toBeTruthy();
  });

  it('shows a stored 0 as blank, not "0"', () => {
    render(<DecisionBindingControl surface="Tool Selection" value={row(0)} onChange={vi.fn()} />);
    const input = screen.getByLabelText(/Time limit/) as HTMLInputElement;
    expect(input.value).toBe('');
    expect(input.placeholder).toBe('Default');
  });

  it('shows a stored value and clears it back to the default', async () => {
    const onChange = vi.fn();
    render(<DecisionBindingControl surface="Tool Selection" value={row(1500)} onChange={onChange} />);
    const input = screen.getByLabelText(/Time limit/) as HTMLInputElement;
    expect(input.value).toBe('1500');
    await userEvent.clear(input);
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ latency_budget_ms: undefined }));
  });

  it('flags 0 with an inline error and does not save it as a limit', async () => {
    const onChange = vi.fn();
    render(<DecisionBindingControl surface="Tool Selection" value={row()} onChange={onChange} />);
    await userEvent.type(screen.getByLabelText(/Time limit/), '0');
    expect(screen.getByRole('alert').textContent).toMatch(/above 0/);
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ latency_budget_ms: undefined }));
  });
});
