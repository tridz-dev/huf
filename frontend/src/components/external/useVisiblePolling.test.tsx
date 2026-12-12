// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import { useVisiblePolling } from './useVisiblePolling';

function Probe({ tick }: { tick: () => void }) {
  useVisiblePolling(tick, 10_000);
  return null;
}

const setVisibility = (state: 'visible' | 'hidden') => {
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
  document.dispatchEvent(new Event('visibilitychange'));
};

beforeEach(() => { vi.useFakeTimers(); setVisibility('visible'); });
afterEach(() => vi.useRealTimers());

describe('useVisiblePolling', () => {
  it('ticks every interval while visible', () => {
    const tick = vi.fn();
    render(<Probe tick={tick} />);
    vi.advanceTimersByTime(30_000);
    expect(tick).toHaveBeenCalledTimes(3);
  });

  it('stops on unmount', () => {
    const tick = vi.fn();
    const { unmount } = render(<Probe tick={tick} />);
    vi.advanceTimersByTime(10_000);
    unmount();
    vi.advanceTimersByTime(60_000);
    expect(tick).toHaveBeenCalledTimes(1);
  });

  it('pauses while hidden and catches up when visible again', () => {
    const tick = vi.fn();
    render(<Probe tick={tick} />);
    setVisibility('hidden');
    vi.advanceTimersByTime(60_000);
    expect(tick).not.toHaveBeenCalled();
    setVisibility('visible');
    expect(tick).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(10_000);
    expect(tick).toHaveBeenCalledTimes(2);
  });
});
