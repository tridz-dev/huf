// @vitest-environment jsdom
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { StepConnect } from './StepConnect';
import { draftFromEntry } from './setupState';

const transports = [
  { id: 'systemone', label: 'System One', default_endpoint_path: '/v1/systemone', available: true },
  { id: 'litellm_proxy_decisions', label: 'LiteLLM proxy (OpenAI Decisions)', default_endpoint_path: '/v1/decisions', available: true },
] as never;

describe('StepConnect endpoint path', () => {
  it('follows the chosen protocol instead of keeping the previous default', () => {
    const draft = { ...draftFromEntry({ key: 'custom/x', label: 'X', adapter_id: 'structured_llm', wire_protocol: 'systemone', endpoint_path: '/v1/systemone', provider_model_id: 'm', providers: [], capabilities: {}, needs: [] } as never), label: 'X' };
    const onChange = vi.fn();
    render(<StepConnect draft={draft} entry={null} transports={transports} errors={{}} showErrors={false} onChange={onChange} />);
    fireEvent.click(screen.getByRole('combobox', { name: /wire protocol/i }));
    fireEvent.click(screen.getByRole('option', { name: 'LiteLLM proxy (OpenAI Decisions)' }));
    expect(onChange).toHaveBeenCalledWith({ wireProtocol: 'litellm_proxy_decisions', endpointPath: '/v1/decisions' });
  });
});
