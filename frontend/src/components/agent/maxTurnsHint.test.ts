import { describe, expect, it } from 'vitest';
import { maxTurnsHint } from './maxTurnsHint';

describe('maxTurnsHint', () => {
  it('states the ceiling', () => {
    expect(maxTurnsHint(10, 20)).toContain('Capped at 20');
  });
  it('warns when the value exceeds the ceiling', () => {
    expect(maxTurnsHint(50, 20)).toContain('stop after 20');
  });
});
