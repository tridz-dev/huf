import { useCallback, useEffect, useRef, useState } from 'react';
import { getLibrary, type LibraryPage, type LibraryQuery, type LibraryRow } from '@/services/knowledge/libraryApi';

const PAGE = 20;

/** Server-driven library list. Filter, sort and counts all come from the backend. */
export function useLibrary(query: Omit<LibraryQuery, 'start' | 'limit'>) {
  const [items, setItems] = useState<LibraryRow[]>([]);
  const [page, setPage] = useState<Pick<LibraryPage, 'total' | 'hasMore' | 'summary'> | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<Error | null>(null);
  const seq = useRef(0);
  const { search, health, sort } = query;

  const load = useCallback(
    async (start: number) => {
      const mine = ++seq.current;
      if (start === 0) setLoading(true); else setLoadingMore(true);
      try {
        const r = await getLibrary({ search, health, sort, start, limit: PAGE });
        if (mine !== seq.current) return;
        setItems((cur) => (start === 0 ? r.items : [...cur, ...r.items]));
        setPage({ total: r.total, hasMore: r.hasMore, summary: r.summary });
        setError(null);
      } catch (e) {
        if (mine !== seq.current) return;
        setError(e instanceof Error ? e : new Error('Could not load knowledge sources'));
      } finally {
        if (mine === seq.current) {
          setLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [search, health, sort],
  );

  useEffect(() => {
    void load(0);
  }, [load]);

  return {
    items,
    summary: page?.summary ?? null,
    total: page?.total,
    hasMore: !!page?.hasMore,
    initialLoading: loading,
    loadingMore,
    error,
    reload: () => load(0),
    loadMore: () => load(items.length),
  };
}
