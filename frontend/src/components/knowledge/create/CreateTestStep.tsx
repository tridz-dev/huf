import { displaySnippet } from '@/lib/knowledge/displaySnippet';
import { useEffect, useState } from 'react';
import { Check, Loader2, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { getKnowledgeSource } from '@/services/knowledgeApi';
import { playgroundSearch, type PlaygroundChunk } from '@/services/knowledge/insightsApi';
import { getFrappeErrorMessage } from '@/lib/frappe-error';
import { isSmartSearch } from './createSourceHelpers';
import { errorReason } from '../import/ingestionLabels';
import type { KnowledgeSourceDoc } from '@/types/knowledge.types';

interface Props {
  source: KnowledgeSourceDoc;
  onResult: (tested: boolean) => void;
}

interface Ready {
  label: string;
  value: string;
  ok: boolean | null;
}

function readiness(doc: KnowledgeSourceDoc): Ready[] {
  const smart = isSmartSearch(doc.knowledge_type);
  const model = doc.embedding_model?.trim();
  const chunks = doc.total_chunks ?? 0;
  const indexing = doc.status === 'Indexing' || doc.status === 'Pending' || doc.status === 'Rebuilding';
  return [
    smart
      ? { label: 'Embedding provider', value: model ? model : 'No model chosen', ok: !!model }
      : { label: 'Search method', value: 'Keyword, no provider needed', ok: true },
    doc.status === 'Error'
      ? { label: 'Index', value: doc.error_message ? errorReason(doc.error_message) : 'Indexing failed', ok: false }
      : chunks > 0
        ? { label: 'Index', value: `${chunks.toLocaleString()} ${chunks === 1 ? 'chunk' : 'chunks'}, ready`, ok: true }
        : { label: 'Index', value: indexing ? 'Still indexing, results appear when it finishes' : 'Empty, add content first', ok: indexing ? null : false },
    { label: 'Reranker', value: 'Not configured, optional', ok: null },
  ];
}

/** Step 4: provider readiness check plus an inline first test query with ranked passages. */
export function CreateTestStep({ source, onResult }: Props) {
  const [doc, setDoc] = useState<KnowledgeSourceDoc>(source);
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<PlaygroundChunk[] | null>(null);
  const [ms, setMs] = useState(0);

  useEffect(() => {
    let live = true;
    const load = () => getKnowledgeSource(source.name).then((d) => live && setDoc(d)).catch(() => undefined);
    void load();
    const t = setInterval(() => void load(), 4000);
    return () => {
      live = false;
      clearInterval(t);
    };
  }, [source.name]);

  const rows = readiness(doc);
  const blocked = rows.some((r) => r.ok === false);

  const run = async () => {
    if (!query.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await playgroundSearch({ knowledgeSource: source.name, query: query.trim(), topK: 3 });
      setResults(res.results ?? []);
      setMs(res.stats?.latency_ms ?? 0);
      onResult(true);
    } catch (e) {
      setResults(null);
      setError(getFrappeErrorMessage(e) || 'The test search failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5" data-testid="create-test-step">
      <div className="space-y-2" data-testid="readiness">
        <h3 className="text-sm font-semibold text-ink">Readiness</h3>
        <ul className="divide-y divide-border rounded-xl border border-border bg-card text-sm">
          {rows.map((r) => (
            <li key={r.label} className="flex items-center justify-between gap-3 px-3 py-2">
              <span className="text-steel">{r.label}</span>
              <span className="flex min-w-0 items-center gap-1.5 text-ink">
                {r.ok === true && <Check className="size-3.5 shrink-0 text-good" aria-hidden />}
                {r.ok === false && <X className="size-3.5 shrink-0 text-destructive" aria-hidden />}
                {r.ok === null && r.value.startsWith('Still') && <Loader2 className="size-3.5 shrink-0 animate-spin text-steel" aria-hidden />}
                <span className="truncate">{r.value}</span>
              </span>
            </li>
          ))}
        </ul>
      </div>
      <div className="space-y-2">
        <h3 className="text-sm font-semibold text-ink">Try a question</h3>
        <div className="flex gap-2">
          <Input
            aria-label="Test question"
            placeholder="Ask something your documents should answer"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault(); // inside the wizard form: Enter runs the test, it does not advance
                void run();
              }
            }}
          />
          <Button type="button" onClick={() => void run()} disabled={busy || !query.trim() || blocked} title={blocked ? 'Fix the readiness items above first' : undefined}>
            {busy && <Loader2 className="mr-1.5 size-4 animate-spin" aria-hidden />}
            Run test
          </Button>
        </div>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        {results && results.length === 0 && <p className="text-sm text-steel">No passages matched. Try different words, or add more content.</p>}
        {results && results.length > 0 && (
          <div className="space-y-2" data-testid="test-results">
            <ul className="space-y-2">
              {results.map((r) => (
                <li key={r.chunk_id} className="rounded-xl border border-border bg-card p-3 text-sm">
                  <div className="mb-1 flex items-center justify-between gap-2 text-xs text-steel">
                    <span className="truncate font-medium text-ink">{r.input_title || r.title || r.source}</span>
                    {r.score > 0.005 && <span className="tabular-nums">{r.score > 1 ? `keyword relevance ${r.score.toFixed(2)}` : r.score.toFixed(2)}</span>}
                  </div>
                  <p className="line-clamp-3 text-steel">{displaySnippet(r.text)}</p>
                </li>
              ))}
            </ul>
            <p className="text-xs text-steel">{results.length} relevant {results.length === 1 ? 'passage' : 'passages'} found in {Math.round(ms)} ms.</p>
          </div>
        )}
      </div>
    </div>
  );
}
