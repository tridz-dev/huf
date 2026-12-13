import { describe, expect, it } from 'vitest';
import { isMissingProviderKeyError, providerNameFromError } from './providerKey';

describe('isMissingProviderKeyError', () => {
  it('matches the raw credential error', () => {
    const raw = 'Password not found for AI Provider OpenAI api_key';
    expect(isMissingProviderKeyError(raw)).toBe(true);
    expect(providerNameFromError(raw)).toBe('OpenAI');
  });
  it('matches the reworded server copy and Error objects', () => {
    const copy = 'The AI provider Anthropic has no key saved. Open AI Providers to add it.';
    expect(isMissingProviderKeyError(new Error(copy))).toBe(true);
    expect(providerNameFromError({ message: copy })).toBe('Anthropic');
  });
  it('matches loose phrasing', () => {
    expect(isMissingProviderKeyError('Missing API key for provider')).toBe(true);
  });
  it('ignores unrelated failures', () => {
    expect(isMissingProviderKeyError('Request timed out')).toBe(false);
    expect(isMissingProviderKeyError('Rate limit exceeded for your key')).toBe(false);
    expect(isMissingProviderKeyError(undefined)).toBe(false);
    expect(providerNameFromError('boom')).toBeNull();
  });
});
