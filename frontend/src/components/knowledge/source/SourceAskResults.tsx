/** State D of the source page: the passages an ask returned, as ResultCards. */
import { useCallback, useState } from 'react';
import { AlertCircle } from 'lucide-react';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Skeleton } from '@/components/ui/skeleton';
import { ResultCard, ResultsNote } from '@/components/patterns';
import { playgroundSearch } from '@/services/knowledge/insightsApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import type { KnowledgeSourceDoc } from '@/types/knowledge.types';
import { ImageThumbs } from './ImageThumbs';
import { dedupeLines, locationOf, matchLevels, normalizeResults, type TestResult } from '../import/testSearchHelpers';

export function useSourceAsk(source: KnowledgeSourceDoc) {
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<TestResult[] | null>(null);
  const [asked, setAsked] = useState('');
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(
    async (q: string) => {
      const text = q.trim();
      if (!text) return;
      setSearching(true);
      setError(null);
      setAsked(text);
      try {
        const response = await playgroundSearch({ knowledgeSource: source.name, query: text, topK: 5 });
        const skipped = response.stats.per_source.find((entry) => entry.source === source.name)?.skipped;
        if (skipped) {
          setResults(null);
          setError(response.errors?.find((entry) => entry.source === source.name)?.reason
            ?? response.diagnostics.find((entry) => entry.source === source.name)?.reason
            ?? 'Search is unavailable for this source.');
          return;
        }
        setResults(normalizeResults(response.results));
      } catch (e) {
        setResults(null);
        setError(getFrappeErrorMessage(e) || 'We could not run that search. Try again.');
      } finally {
        setSearching(false);
      }
    },
    [source.name],
  );

  const clear = useCallback(() => {
    setResults(null);
    setAsked('');
    setError(null);
  }, []);

  return { run, clear, searching, results, asked, error };
}

export interface SourceAskResultsProps {
  asked: string;
  searching: boolean;
  results: TestResult[] | null;
  error: string | null;
  onClear: () => void;
  onOpenDocument: (r: TestResult) => void;
}

function typeOf(name: string): string | undefined {
  const m = /\.([a-z0-9]{2,5})$/i.exec(name.trim());
  return m ? m[1].toUpperCase() : undefined;
}

export function SourceAskResults({ asked, searching, results, error, onClear, onOpenDocument }: SourceAskResultsProps) {
  if (searching) {
    return (
      <div className="space-y-3" aria-busy="true" data-testid="ask-loading">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-24 w-full" />
        ))}
      </div>
    );
  }
  if (error) {
    return (
      <Alert variant="destructive">
        <AlertCircle className="h-4 w-4" />
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (results === null) return null;
  if (results.length === 0) {
    return (
      <div className="space-y-2">
        <ResultsNote onClear={onClear}>No passages found.</ResultsNote>
        <p className="py-4 text-center text-ui-text text-steel">Nothing matched. Try different words.</p>
      </div>
    );
  }
  // Honest strength: matchLevels already handles vector vs keyword score scales; no raw score is shown.
  const levels = matchLevels(results);
  return (
    <div className="space-y-3">
      <ResultsNote onClear={onClear}>These are the passages your agents would read.</ResultsNote>
      {results.map((r, i) => {
        const name = r.input_title || r.title || 'Untitled document';
        return (
          <div key={r.chunk_id ?? i} className="space-y-2">
          <ResultCard
            title={name}
            type={typeOf(name)}
            location={locationOf(r) || undefined}
            snippet={dedupeLines(String(r.text ?? ''))}
            query={asked}
            match={levels[i]}
            onOpen={() => onOpenDocument(r)}
            openLabel="Open document"
          />
          <ImageThumbs metadata={r.metadata} />
          </div>
        );
      })}
    </div>
  );
}
