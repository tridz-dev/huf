import { describe, expect, it } from 'vitest';
import { linkRoutes } from './link-routes';

const sources = import.meta.glob('../**/*.{ts,tsx}', { query: '?raw', import: 'default', eager: true }) as Record<string, string>;

describe('agent route links', () => {
  it('encodes names containing / ? #', () => {
    expect(linkRoutes.agent('a/b?c#d')).toBe('/agents/a%2Fb%3Fc%23d');
  });

  it('no source builds an /agents/ path from a raw interpolation', () => {
    const offenders = Object.entries(sources)
      .filter(([file]) => !file.includes('.test.') && !file.endsWith('link-routes.ts'))
      .filter(([, text]) => /\/agents\/\$\{(?!encodeURIComponent)/.test(text) || /\/agents\/\$\{encodeURIComponent/.test(text))
      .map(([file]) => file);
    expect(offenders).toEqual([]);
  });
});
