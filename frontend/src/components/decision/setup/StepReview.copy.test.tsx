// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { StepReview } from './StepReviewDone';
import { buildSetupInput, draftFromEntry, validateConnect } from './setupState';

const transports = [
  { id: 'systemone', label: 'System One', default_endpoint_path: '/v1/systemone', available: true },
  { id: 'litellm_proxy_decisions', label: 'LiteLLM proxy (OpenAI Decisions)', default_endpoint_path: '/v1/decisions', available: true },
] as never;

const entry = { key: 'custom/x', label: 'X', adapter_id: 'jev_system_one', wire_protocol: 'litellm_proxy_decisions', endpoint_path: '/v1/decisions', provider_model_id: 'm', providers: [], capabilities: {}, needs: [], auth: 'none' } as never;

afterEach(cleanup);

describe('review step copy', () => {
  it('names the protocol, not the internal adapter, for another protocol', () => {
    const draft = { ...draftFromEntry(entry), label: 'X', baseUrl: 'https://proxy.test' };
    render(<StepReview draft={draft} providerLabel="" transports={transports} />);
    const text = document.body.textContent ?? '';
    expect(text).not.toContain('Jev System One');
    expect(screen.getByText('Decision method').nextSibling?.textContent).toBe('LiteLLM proxy (OpenAI Decisions)');
  });

  it('shows a cleaned address with no double slash', () => {
    const draft = { ...draftFromEntry(entry), label: 'X', baseUrl: '  https://proxy.test/  ' };
    render(<StepReview draft={draft} providerLabel="" transports={transports} />);
    expect(document.body.textContent).toContain('https://proxy.test/v1/decisions');
    expect(document.body.textContent).not.toContain('//v1');
  });

  it('saves the cleaned address and path', () => {
    const draft = { ...draftFromEntry(entry), label: 'X', baseUrl: ' https://proxy.test/// ', endpointPath: ' /v1/decisions ' };
    const input = buildSetupInput(draft);
    expect(input.custom?.base_url).toBe('https://proxy.test');
    expect(input.custom?.endpoint_path).toBe('/v1/decisions');
    expect(validateConnect({ ...draft, modelId: 'm' }, transports, false).baseUrl).toBeUndefined();
  });
});
