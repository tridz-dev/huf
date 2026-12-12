import { useEffect, useState } from 'react';
import { getAgentSettings } from '@/services/agentSettingsApi';
import { DEFAULT_MAX_TURNS_CEILING } from './maxTurnsHint';

/** The site-wide ceiling; falls back to the server default while loading or when unreadable. */
export function useMaxTurnsCeiling(): number {
  const [ceiling, setCeiling] = useState(DEFAULT_MAX_TURNS_CEILING);
  useEffect(() => {
    let live = true;
    getAgentSettings()
      .then((doc) => {
        const n = Number((doc as { max_turns_ceiling?: number } | undefined)?.max_turns_ceiling);
        if (live && Number.isFinite(n) && n >= 1) setCeiling(n);
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);
  return ceiling;
}
