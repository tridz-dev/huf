// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentDoc, AIProvider } from '@/types/agent.types';
import { emptyPlaygroundConfig, type PlaygroundConfig } from './types';

const toast = vi.hoisted(() => ({ error: vi.fn(), info: vi.fn(), success: vi.fn() }));
vi.mock('sonner', () => ({ toast }));
vi.mock('@/services/providerApi', () => ({ getModels: vi.fn() }));

import { getModels } from '@/services/providerApi';
import { ConfigStrip } from './ConfigStrip';

const agents = [{ name: 'AG-1', agent_name: 'Helper', provider: 'prov-a', model: 'mod-a' }] as unknown as AgentDoc[];
const providers = [
  { name: 'prov-a', provider_name: 'Prov A' },
  { name: 'prov-b', provider_name: 'Prov B' },
] as unknown as AIProvider[];

const cfg = (over: Partial<PlaygroundConfig> = {}): PlaygroundConfig => ({ ...emptyPlaygroundConfig(), ...over });

function mount(config: PlaygroundConfig, extra: { compact?: boolean } = {}) {
  const onChange = vi.fn();
  render(<ConfigStrip agents={agents} providers={providers} config={config} onChange={onChange} {...extra} />);
  return onChange;
}

beforeEach(() => {
  vi.resetAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(getModels).mockResolvedValue([{ name: 'mod-a', model_name: 'Model A' }] as never);
});

describe('ConfigStrip', () => {
  it('does not fetch models until a provider is chosen and disables the model picker', () => {
    mount(cfg());
    expect(getModels).not.toHaveBeenCalled();
    expect(screen.getByRole('combobox', { name: 'Model' })).toBeDisabled();
  });

  it('fetches text models for the chosen provider', async () => {
    mount(cfg({ provider: 'prov-a' }));
    await waitFor(() => expect(getModels).toHaveBeenCalledWith({ provider: 'prov-a', modality: 'Text' }));
  });

  it('accepts a paginated models response', async () => {
    vi.mocked(getModels).mockResolvedValue({ items: [{ name: 'mod-p', model_name: 'Paged' }] } as never);
    mount(cfg({ provider: 'prov-a', model: 'mod-p' }));
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Model' })).toHaveTextContent('Paged'));
  });

  it('toasts and leaves an empty list when the model fetch fails', async () => {
    vi.mocked(getModels).mockRejectedValue(new Error('nope'));
    mount(cfg({ provider: 'prov-a' }));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.error.mock.calls[0][0]).toMatch(/Failed to load models/);
  });

  it('ignores a model response that arrives after unmount', async () => {
    let resolve!: (v: unknown) => void;
    vi.mocked(getModels).mockReturnValue(new Promise((r) => { resolve = r; }) as never);
    const { unmount } = render(
      <ConfigStrip agents={agents} providers={providers} config={cfg({ provider: 'prov-a' })} onChange={vi.fn()} />,
    );
    unmount();
    resolve([{ name: 'late' }]);
    await Promise.resolve();
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('typing temperature and max tokens reports raw strings', () => {
    const onChange = mount(cfg({ provider: 'prov-a' }));
    fireEvent.change(screen.getByLabelText('Temperature'), { target: { value: '0.' } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ temperature: '0.' }));
    fireEvent.change(screen.getByLabelText('Max tokens'), { target: { value: '99' } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ maxTokens: '99' }));
  });

  it('picking an agent autofills its provider and model', async () => {
    const onChange = mount(cfg());
    fireEvent.click(screen.getByRole('combobox', { name: 'Agent' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Helper' }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ agentName: 'AG-1', provider: 'prov-a', model: 'mod-a' }));
  });

  it('switching back to direct clears only the agent name', async () => {
    const onChange = mount(cfg({ agentName: 'AG-1', provider: 'prov-a', model: 'mod-a' }));
    fireEvent.click(screen.getByRole('combobox', { name: 'Agent' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Direct (no agent)' }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ agentName: '', provider: 'prov-a', model: 'mod-a' }));
  });

  it('changing provider resets the model', async () => {
    const onChange = mount(cfg({ provider: 'prov-a', model: 'mod-a' }));
    fireEvent.click(screen.getByRole('combobox', { name: 'Provider' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Prov B' }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ provider: 'prov-b', model: '' }));
  });

  it('compact layout renders the same four controls', () => {
    mount(cfg({ provider: 'prov-a' }), { compact: true });
    for (const name of ['Agent', 'Provider', 'Model']) expect(screen.getByRole('combobox', { name })).toBeInTheDocument();
    expect(screen.getByLabelText('Temperature')).toBeInTheDocument();
  });
});
