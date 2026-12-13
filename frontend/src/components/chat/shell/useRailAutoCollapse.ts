import { useEffect, useRef } from 'react';

interface Args {
  /** Desktop only: the mobile drawer is not a column and never auto-collapses. */
  enabled: boolean;
  /** Whether a right pane (artifact / analytics) is currently on screen. */
  paneOpen: boolean;
  railOpen: boolean;
  /** Sets rail visibility without persisting it as the user's own choice. */
  setRailOpen: (open: boolean) => void;
}

/**
 * Opening the right pane collapses the rail to give the transcript room, and
 * closing it restores the rail, unless the user changed the rail themselves
 * in between (then their choice stands). The auto change is never written to
 * the persisted rail preference.
 */
export function useRailAutoCollapse({ enabled, paneOpen, railOpen, setRailOpen }: Args) {
  const autoCollapsed = useRef(false);
  // The user took over the rail while this pane was open: leave it alone until the pane closes.
  const userOverride = useRef(false);
  const expectedOpen = useRef(railOpen);

  useEffect(() => {
    if (!enabled) {
      autoCollapsed.current = false;
      userOverride.current = false;
      expectedOpen.current = railOpen;
      return;
    }
    if (railOpen !== expectedOpen.current) {
      userOverride.current = true;
      autoCollapsed.current = false;
    }
    if (!paneOpen) {
      userOverride.current = false;
      if (autoCollapsed.current) {
        autoCollapsed.current = false;
        expectedOpen.current = true;
        if (!railOpen) setRailOpen(true);
        return;
      }
    } else if (railOpen && !autoCollapsed.current && !userOverride.current) {
      autoCollapsed.current = true;
      expectedOpen.current = false;
      setRailOpen(false);
      return;
    }
    expectedOpen.current = railOpen;
  }, [enabled, paneOpen, railOpen, setRailOpen]);
}
