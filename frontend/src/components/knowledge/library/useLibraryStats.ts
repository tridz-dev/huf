import { useCallback, useEffect, useState } from 'react';
import { getAgentCountsBySource } from '@/services/knowledge/usageApi';

/** "Used by N agents" per source. Document counts and health come from get_library. */
export function useLibraryStats(refreshKey: unknown) {
  const [agents, setAgents] = useState<Record<string, number>>({});

  useEffect(() => {
    let alive = true;
    // Failure only hides the "Used by" line; it never changes a source's status.
    getAgentCountsBySource()
      .then((r) => alive && setAgents(r))
      .catch(() => alive && setAgents({}));
    return () => {
      alive = false;
    };
  }, [refreshKey]);

  const agentsFor = useCallback((name: string) => agents[name] ?? 0, [agents]);
  return { agentsFor };
}
