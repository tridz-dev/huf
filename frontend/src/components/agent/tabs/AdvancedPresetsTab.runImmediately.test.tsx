// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { UseFormReturn } from 'react-hook-form';
import type { AgentFormValues } from '../types';
import { AdvancedPresetsTab } from './AdvancedPresetsTab';
import { renderTab } from './testHarness';

vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
vi.mock('@/services/agentSettingsApi', () => ({ getAgentSettings: vi.fn().mockResolvedValue({ max_turns_ceiling: 12 }) }));
vi.mock('@/components/ui/select', () => import('./selectMock').then((m) => m.selectMock()));

function mount(values: Partial<AgentFormValues> = {}) {
  let form!: UseFormReturn<AgentFormValues>;
  renderTab((f) => <AdvancedPresetsTab form={f} allModels={[]} summaryPromptOptions={[]} />, values, (f) => { form = f; });
  return () => form;
}
const open = () => userEvent.click(screen.getByRole('button', { name: /Show developer options/ }));

describe('Run immediately row', () => {
  it('shows the title and the sync + streaming help text', async () => {
    mount();
    await open();
    expect(screen.getByText('Run immediately')).toBeInTheDocument();
    expect(screen.getByText(/Replies synchronously instead of queueing/)).toBeInTheDocument();
    expect(screen.getByText(/Also enables token streaming in chat for this agent/)).toBeInTheDocument();
  });
  it('toggle writes a boolean and marks the form dirty', async () => {
    const f = mount({ run_immediately: false });
    await open();
    const sw = screen.getAllByRole('switch').find((s) => s.closest('div')?.textContent?.includes('Run immediately'))!;
    await userEvent.click(sw);
    expect(f().getValues('run_immediately')).toBe(true);
    expect(f().formState.dirtyFields.run_immediately).toBe(true);
    await userEvent.click(sw);
    expect(f().getValues('run_immediately')).toBe(false);
  });
  it('is not offered for a voice-only agent', async () => {
    mount({ agent_modality: 'Voice' });
    const btn = screen.queryByRole('button', { name: /Show developer options/ });
    if (btn) await userEvent.click(btn);
    expect(screen.queryByText('Run immediately')).not.toBeInTheDocument();
  });
});
