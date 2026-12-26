// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ProviderLogo, ProviderLogoRow, brandForModel, PROVIDER_LABELS } from '../ProviderLogos';

afterEach(cleanup);

describe('ProviderLogos', () => {
  it('gives each logo an accessible name', () => {
    render(<ProviderLogoRow />);
    for (const label of Object.values(PROVIDER_LABELS)) {
      expect(screen.getByRole('img', { name: label })).toBeTruthy();
    }
    expect(Object.values(PROVIDER_LABELS)).toContain('Z.ai (Zhipu GLM)');
  });

  it('applies size', () => {
    render(<ProviderLogo brand="openai" size={32} />);
    expect(screen.getByRole('img', { name: 'OpenAI' }).getAttribute('width')).toBe('32');
  });

  it('maps model ids to brands', () => {
    expect(brandForModel('gpt-5')).toBe('openai');
    expect(brandForModel('o3-mini')).toBe('openai');
    expect(brandForModel('claude-sonnet-4')).toBe('anthropic');
    expect(brandForModel('deepseek-chat')).toBe('deepseek');
    expect(brandForModel('glm-4.6')).toBe('zdotai');
    expect(brandForModel('kimi-k2')).toBe('moonshotai');
    expect(brandForModel('llama-3')).toBeUndefined();
  });
});
