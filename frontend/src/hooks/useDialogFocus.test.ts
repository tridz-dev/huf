import { describe, expect, it } from 'vitest';
import { focusBefore, trapTarget } from './useDialogFocus';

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

describe('focusBefore', () => {
  const el = (inside: boolean, connected = true) => ({ isConnected: connected, inside }) as unknown as HTMLElement;
  const container = { contains: (e: { inside: boolean }) => e.inside } as unknown as HTMLElement;
  it('skips elements inside the container and detached ones', () => {
    const opener = el(false);
    expect(focusBefore(container, [el(false, false), opener, el(true)])).toBe(opener);
  });
  it('returns null when nothing qualifies', () => expect(focusBefore(container, [el(true)])).toBeNull());
});
