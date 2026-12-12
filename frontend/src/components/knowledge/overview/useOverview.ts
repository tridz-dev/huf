import { useCallback, useEffect, useState } from 'react';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { getOverview, type OverviewData } from '@/services/knowledge/insightsApi';

export function useOverview(days: number) {
  const [data, setData] = useState<OverviewData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [bump, setBump] = useState(0);
  const reload = useCallback(() => setBump((b) => b + 1), []);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    getOverview(days)
      .then((d) => {
        if (!alive) return;
        setData(d);
        setError(null);
      })
      .catch((e) => alive && setError(getFrappeErrorMessage(e) || 'We could not load the overview.'))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [days, bump]);

  return { data, error, loading, reload };
}
