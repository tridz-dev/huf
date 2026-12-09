import { describe, expect, it } from 'vitest';
import { playgroundModeFromSearch } from './types';

describe('playgroundModeFromSearch', () => {
  it('opens the Decision tab for the Run in Playground link', () => {
    expect(playgroundModeFromSearch('?mode=decision&policy=p1&model=jev-1-13')).toBe('decision');
  });

  it('accepts every known tab', () => {
    expect(playgroundModeFromSearch(new URLSearchParams('mode=compare'))).toBe('compare');
    expect(playgroundModeFromSearch('mode=playground')).toBe('playground');
  });

  it('falls back to the default tab for a missing or unknown mode', () => {
    expect(playgroundModeFromSearch('')).toBe('playground');
    expect(playgroundModeFromSearch('mode=bogus')).toBe('playground');
  });
});
