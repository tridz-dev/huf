import { describe, expect, it } from 'vitest';
import type { TransportInfo } from '@/types/decision.types';
import type { SetupEntry } from '@/services/decision/decisionSetupApi';
import {
  buildSetupInput,
  draftFromBackend,
  draftFromEntry,
  searchEntries,
  validateAbilities,
  validateConnect,
} from './setupState';

const transports: TransportInfo[] = [
  { id: 'systemone', label: 'System One', default_endpoint_path: '/v1/systemone', available: true, unavailable_reason: null, config_fields: [] },
  { id: 'litellm_sdk', label: 'LiteLLM SDK', default_endpoint_path: '', available: false, unavailable_reason: 'LiteLLM is too old.', config_fields: [] },
];

const custom: SetupEntry = {
  key: 'custom/system-one', label: 'Custom endpoint (System One)', vendor: 'Custom', family: 'Custom', adapter_id: 'structured_llm',
  wire_protocol: 'systemone', default_base_url: null, endpoint_path: '/v1/systemone', provider_model_id: '', capabilities: {},
  pricing: null, docs_url: null, needs: ['api_key', 'base_url'], source: 'builtin', provider_brand: 'other', provider_ready: false, providers: [],
};

describe('auth modes', () => {
  const optional: SetupEntry = { ...custom, needs: ['base_url', 'model_id'], auth: 'optional' };
  const ready = { label: 'a', modelId: 'm', baseUrl: 'https://x.test', wireProtocol: 'systemone' };

  it('requires an explicit choice for an optional-key entry', () => {
    const d = { ...draftFromEntry(optional), ...ready };
    expect(d.authChoice).toBe('');
    expect(validateConnect(d, transports, false).authChoice).toBeTruthy();
  });

  it('accepts no-key and never sends a key or provider for it', () => {
    const d = { ...draftFromEntry(optional), ...ready, authChoice: 'none' as const, apiKey: 'leftover', provider: 'P' };
    expect(Object.keys(validateConnect(d, transports, false))).toEqual([]);
    const input = buildSetupInput(d);
    expect(input.api_key).toBeUndefined();
    expect(input.provider).toBeUndefined();
    expect(input.custom?.auth_choice).toBe('none');
  });

  it('asks for the key when the key choice is made', () => {
    const d = { ...draftFromEntry(optional), ...ready, authChoice: 'key' as const };
    expect(validateConnect(d, transports, false).apiKey).toBeTruthy();
  });

  it('treats auth none as no key, and a missing auth field by needs', () => {
    expect(draftFromEntry({ ...custom, needs: ['base_url'], auth: 'none' }).authChoice).toBe('none');
    expect(draftFromEntry(custom).auth).toBe('needs_key');
  });
});

describe('setupState', () => {
  it('starts a custom entry with an empty name and default capabilities', () => {
    const d = draftFromEntry(custom);
    expect(d.label).toBe('');
    expect(d.needsBaseUrl).toBe(true);
    expect(d.capabilities.supports_judge).toBe(true);
    expect(d.capabilities.supports_probabilities).toBe(false);
  });

  it('reports every missing connection field in plain language', () => {
    const errors = validateConnect(draftFromEntry(custom), transports, false);
    expect(Object.keys(errors).sort()).toEqual(['apiKey', 'baseUrl', 'label', 'modelId']);
  });

  it('accepts a complete custom endpoint', () => {
    const d = { ...draftFromEntry(custom), label: 'Clef', modelId: 'clef', baseUrl: 'https://x.test', apiKey: 'k' };
    expect(validateConnect(d, transports, false)).toEqual({});
  });

  it('rejects an unavailable wire protocol with its reason', () => {
    const d = { ...draftFromEntry(custom), label: 'a', modelId: 'm', baseUrl: 'https://x.test', apiKey: 'k', wireProtocol: 'litellm_sdk' };
    expect(validateConnect(d, transports, false).wireProtocol).toBe('LiteLLM is too old.');
  });

  it('lets a saved provider key stand in for a typed key', () => {
    const d = { ...draftFromEntry(custom), label: 'a', modelId: 'm', baseUrl: 'https://x.test' };
    expect(validateConnect(d, transports, true).apiKey).toBeUndefined();
  });

  it('needs no key, address or wire for a local method', () => {
    const d = draftFromBackend({ adapter_id: 'local_rules', label: 'Local Rules', source: 'builtin', local: true });
    expect(validateConnect(d, transports, false)).toEqual({});
    const input = buildSetupInput(d);
    expect(input.catalog_key).toBeUndefined();
    expect(input.api_key).toBeUndefined();
    expect(input.custom?.wire_protocol).toBe('');
  });

  it('requires one question kind', () => {
    const d = draftFromEntry(custom);
    d.capabilities = { ...d.capabilities, supports_select: false, supports_judge: false, supports_score: false };
    expect(validateAbilities(d).capabilities).toBeTruthy();
  });

  it('builds the request with the key only when typed', () => {
    const d = { ...draftFromEntry(custom), label: ' Clef ', modelId: 'clef', baseUrl: 'https://x.test', apiKey: ' k ' };
    const input = buildSetupInput(d);
    expect(input.catalog_key).toBe('custom/system-one');
    expect(input.api_key).toBe('k');
    expect(input.custom?.label).toBe('Clef');
  });

  it('searches by label, vendor and model id', () => {
    expect(searchEntries([custom], 'custom')).toHaveLength(1);
    expect(searchEntries([custom], 'zzz')).toHaveLength(0);
  });
});
