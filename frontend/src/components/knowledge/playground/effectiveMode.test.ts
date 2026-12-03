import { describe, expect, it } from 'vitest';
import { effectiveMode } from './effectiveMode';

describe('effectiveMode', () => {
  it('keeps a pick the source can run', () => expect(effectiveMode('hybrid', 'vector', ['vector', 'hybrid'])).toBe('hybrid'));
  it('shows the applied mode when nothing is picked', () => expect(effectiveMode(null, 'keyword', null)).toBe('keyword'));
  it('ignores a pick the source cannot run and uses the applied mode', () => expect(effectiveMode('hybrid', 'vector', ['vector'])).toBe('vector'));
  it('selects the only supported mode when nothing else is known', () => {
    expect(effectiveMode(null, null, ['vector'])).toBe('vector');
    expect(effectiveMode('keyword', null, ['vector'])).toBe('vector');
  });
  it('is null only when nothing is known', () => expect(effectiveMode(null, null, null)).toBeNull());
});
