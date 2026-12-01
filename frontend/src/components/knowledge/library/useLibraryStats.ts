import { useCallback, useEffect, useState } from 'react';
import { getKnowledgeInputCountsBySource } from '@/services/knowledge/countsApi';
import { getAgentCountsBySource } from '@/services/knowledge/usageApi';
import { EMPTY_COUNTS, foldCounts, type InputCounts } from '@/components/agent/knowledge/sourceHealth';

/** Per-source document counts (grouped on the server) and "used by N agents". */
export function useLibraryStats(refreshKey: unknown) {
  const [counts, setCounts] = useState<Record<string, InputCounts>>({});
  const [agents, setAgents] = useState<Record<string, number>>({});
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    let alive = true;
    setFailed(false);
    getKnowledgeInputCountsBySource()
      .then((rows) => {
        if (!alive) return;
        const grouped: Record<string, Array<{ status: string; count: number }>> = {};
        for (const r of rows) (grouped[r.knowledge_source] ??= []).push(r);
        setCounts(Object.fromEntries(Object.entries(grouped).map(([k, v]) => [k, foldCounts(v)])));
      })
      // A failed stats call must not read as "0 documents": flag it instead.
      .catch(() => alive && setFailed(true));
    getAgentCountsBySource()
      .then((r) => alive && setAgents(r))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [refreshKey, attempt]);

  return { statsFailed: failed, retryStats: retry, countsFor: (name: string) => counts[name] ?? EMPTY_COUNTS, agentsFor: (name: string) => agents[name] ?? 0 };
}
