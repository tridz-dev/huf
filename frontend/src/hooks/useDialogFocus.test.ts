import { describe, expect, it } from 'vitest';
import { trapTarget } from './useDialogFocus';

describe('trapTarget', () => {
  it('wraps forward from the last element', () => expect(trapTarget(3, 2, false)).toBe(0));
  it('wraps backward from the first element', () => expect(trapTarget(3, 0, true)).toBe(2));
  it('lets the browser move inside the container', () => {
    expect(trapTarget(3, 1, false)).toBeNull();
    expect(trapTarget(3, 1, true)).toBeNull();
  });
  it('pulls stray focus in', () => {
    expect(trapTarget(3, -1, false)).toBe(0);
    expect(trapTarget(3, -1, true)).toBe(2);
  });
  it('keeps focus on the container when nothing is focusable', () => expect(trapTarget(0, -1, false)).toBe(-1));
});
