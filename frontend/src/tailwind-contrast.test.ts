import { describe, expect, it } from 'vitest';
import resolveConfig from 'tailwindcss/resolveConfig';
import config from '../tailwind.config.js';

describe('steel-soft text contrast', () => {
  it('text-steel-soft resolves to the AA ink step in every variant; border/bg keep the swatch', () => {
    const theme = resolveConfig(config as never).theme as Record<string, Record<string, string>>;
    expect(theme.textColor['steel-soft']).toBe('var(--steel-soft-ink)');
    expect(theme.colors['steel-soft']).toBe('var(--steel-soft)');
  });
});
