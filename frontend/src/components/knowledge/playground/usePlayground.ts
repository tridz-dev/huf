import { useCallback, useState } from 'react';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { playgroundSearch, type PlaygroundResponse } from '@/services/knowledge/insightsApi';
import { clampQuery, DEFAULT_VARIANT, variantBFrom, type Variant } from './playgroundLogic';

export type Mark = 'good' | 'bad';

/** State and the run action of the retrieval playground (variant A, optional B). */
export function usePlayground(knowledgeSource: string, initialQuery = '') {
  const [query, setQuery] = useState(clampQuery(initialQuery));
  const [sources, setSources] = useState<string[]>([knowledgeSource]);
  const [a, setA] = useState<Variant>(DEFAULT_VARIANT);
  const [b, setB] = useState<Variant>(variantBFrom(DEFAULT_VARIANT));
  const [compare, setCompare] = useState(false);
  const [documentFilter, setDocumentFilter] = useState('');
  const [runA, setRunA] = useState<PlaygroundResponse | null>(null);
  const [runB, setRunB] = useState<PlaygroundResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ranAt, setRanAt] = useState<number | null>(null);
  const [marks, setMarks] = useState<Record<string, Mark>>({});

  const run = useCallback(
    async (overrideQuery?: string) => {
      const q = (overrideQuery ?? query).trim();
      if (!q) return;
      setRunning(true);
      setError(null);
      const base = { knowledgeSource, query: q, sources, documentFilter };
      try {
        const [ra, rb] = await Promise.all([
          playgroundSearch({ ...base, topK: a.topK, minScore: a.minScore, mode: a.mode }),
          compare ? playgroundSearch({ ...base, topK: b.topK, minScore: b.minScore, mode: b.mode }) : Promise.resolve(null),
        ]);
        setRunA(ra);
        setRunB(rb);
        setRanAt(Date.now());
        setMarks({});
      } catch (e) {
        setError(getFrappeErrorMessage(e) || 'We could not run that search. Try again.');
      } finally {
        setRunning(false);
      }
    },
    [knowledgeSource, query, sources, documentFilter, a, b, compare],
  );

  const reset = useCallback(() => {
    setA(DEFAULT_VARIANT);
    setB(variantBFrom(DEFAULT_VARIANT));
    setCompare(false);
    setDocumentFilter('');
    setSources([knowledgeSource]);
  }, [knowledgeSource]);

  const mark = useCallback((chunkId: string, m: Mark) => {
    setMarks((cur) => (cur[chunkId] === m ? Object.fromEntries(Object.entries(cur).filter(([k]) => k !== chunkId)) : { ...cur, [chunkId]: m }));
  }, []);

  return {
    query, setQuery: (text: string) => setQuery(clampQuery(text)), sources, setSources, a, setA, b, setB, compare, setCompare,
    documentFilter, setDocumentFilter, runA, runB, running, error, ranAt, marks, mark, run, reset,
  };
}

export type PlaygroundState = ReturnType<typeof usePlayground>;
