import { describe, expect, it } from 'vitest';
import { costSourceNote } from './costSourceNote';
import { confirmGlobalChangeText, priceSourceLine, providerCountsText } from './priceSourceCopy';

describe('priceSourceLine', () => {
  it('provider level', () => {
    expect(priceSourceLine({ level: 'provider', setting: 'genai-prices', provider: 'OpenAI' })).toBe(
      'Price source: genai-prices, set on provider OpenAI (model inherits).',
    );
  });
  it('global Automatic with the concrete list', () => {
    expect(priceSourceLine({ level: 'global', setting: 'Automatic', resolved: 'genai-prices' })).toBe(
      'Price source: Automatic (global default) → genai-prices.',
    );
  });
  it('model level', () => {
    expect(priceSourceLine({ level: 'model', setting: 'LiteLLM' })).toBe('Price source: LiteLLM, set on this model.');
  });
  it('provider reported', () => {
    expect(priceSourceLine({ level: 'provider_reported' })).toBe('Cost reported by provider. Price sources not used.');
  });
  it('is null for old snapshots without a level', () => {
    expect(priceSourceLine({})).toBeNull();
  });
});

describe('copy helpers', () => {
  it('counts', () => {
    expect(providerCountsText(1, 0, 2)).toBe('1 model inherit this · 0 override it · 2 use custom rates');
  });
  it('confirm text', () => {
    expect(confirmGlobalChangeText(12)).toBe('Changes pricing for 12 models from future runs. Past runs keep their price.');
  });
  it('the billed note needs the snapshot to say provider reported', () => {
    expect(costSourceNote({ source: 'provider_reported' }).text).toBe(
      'Estimated. Price source not recorded for older runs.',
    );
    expect(costSourceNote({ source: 'provider_reported', level: 'provider_reported' }).kind).toBe('provider_reported');
  });
});
