import { describe, expect, it } from 'vitest';
import { isNearBottom } from './useChatScrollToBottom';

describe('isNearBottom', () => {
  it('is true at the bottom and within the threshold', () => {
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 600, clientHeight: 400 })).toBe(true);
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 530, clientHeight: 400 })).toBe(true);
  });
  it('is false once the viewer scrolled up', () => {
    expect(isNearBottom({ scrollHeight: 7000, scrollTop: 0, clientHeight: 400 })).toBe(false);
    expect(isNearBottom({ scrollHeight: 1000, scrollTop: 400, clientHeight: 400 })).toBe(false);
  });
});
