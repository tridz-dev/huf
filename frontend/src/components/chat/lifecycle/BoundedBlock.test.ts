import { describe, expect, it } from 'vitest';
import { clampFrameHeight, FRAME_MAX_HEIGHT, FRAME_MIN_HEIGHT } from './BoundedBlock';

describe('clampFrameHeight', () => {
  it('follows content between the bounds', () => {
    expect(clampFrameHeight(210.2)).toBe(211);
  });
  it('never exceeds the cap or collapses below the floor', () => {
    expect(clampFrameHeight(58526)).toBe(FRAME_MAX_HEIGHT);
    expect(clampFrameHeight(5)).toBe(FRAME_MIN_HEIGHT);
    expect(clampFrameHeight(Number.NaN)).toBe(FRAME_MIN_HEIGHT);
  });
});
