// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import { useRailAutoCollapse } from './useRailAutoCollapse';

function setup(enabled = true) {
  return renderHook(
    ({ paneOpen, enabled }) => {
      const [railOpen, setRailOpen] = useState(true);
      useRailAutoCollapse({ enabled, paneOpen, railOpen, setRailOpen });
      return { railOpen, setRailOpen };
    },
    { initialProps: { paneOpen: false, enabled } },
  );
}

describe('useRailAutoCollapse', () => {
  it('collapses on pane open and restores on close', () => {
    const { result, rerender } = setup();
    rerender({ paneOpen: true, enabled: true });
    expect(result.current.railOpen).toBe(false);
    rerender({ paneOpen: false, enabled: true });
    expect(result.current.railOpen).toBe(true);
  });

  it('respects a manual toggle made while the pane is open', () => {
    const { result, rerender } = setup();
    rerender({ paneOpen: true, enabled: true });
    act(() => result.current.setRailOpen(true));
    expect(result.current.railOpen).toBe(true);
    rerender({ paneOpen: false, enabled: true });
    expect(result.current.railOpen).toBe(true);
  });

  it('does not restore a rail the user collapsed themselves', () => {
    const { result, rerender } = setup();
    act(() => result.current.setRailOpen(false));
    rerender({ paneOpen: true, enabled: true });
    rerender({ paneOpen: false, enabled: true });
    expect(result.current.railOpen).toBe(false);
  });

  it('does nothing on mobile', () => {
    const { result, rerender } = setup(false);
    rerender({ paneOpen: true, enabled: false });
    expect(result.current.railOpen).toBe(true);
  });
});
