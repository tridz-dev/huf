import { useCallback, useEffect, useState } from 'react';
import { getProblemCount, getProblems, type ProblemsData } from '@/services/knowledge/problemsApi';

const REFRESH_MS = 30_000;

/** Problems list that refreshes itself; ``expand`` loads one group's rows in full. */
export function useProblems(expand: string) {
  const [data, setData] = useState<ProblemsData | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loadedAt, setLoadedAt] = useState<number | null>(null);

  const reload = useCallback(async () => {
    try {
      setData(await getProblems(expand));
      setError(null);
      setLoadedAt(Date.now());
    } catch (e) {
      setError(e instanceof Error ? e : new Error('Could not load problems'));
    }
  }, [expand]);

  useEffect(() => {
    void reload();
    const t = setInterval(() => void reload(), REFRESH_MS);
    return () => clearInterval(t);
  }, [reload]);

  return { data, error, loadedAt, reload };
}

/** Number for the sidebar badge; a failure just hides the badge. */
export function useProblemCount(enabled: boolean): number {
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    const load = () => getProblemCount().then((c) => alive && setN(c)).catch(() => alive && setN(0));
    load();
    const t = setInterval(load, 60_000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [enabled]);
  return n;
}
