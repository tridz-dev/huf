import { useEffect, useState } from 'react';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { parseCitations, parseSkipped, parseSourcesUsed, type Citation } from './citations';

export interface RunKnowledge {
  citations: Citation[];
  sourcesUsed: string[];
  chunksInjected: number;
  skipped: { source: string; reason: string }[];
}

/** Loads the knowledge provenance stored on an Agent Run. `null` while loading or when the run has none. */
export function useRunKnowledge(runId: string | undefined | null, enabled = true) {
  const [data, setData] = useState<RunKnowledge | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!runId || !enabled) return;
    let cancelled = false;
    setLoading(true);
    db.getDoc(doctype['Agent Run'], runId)
      .then((doc) => {
        if (cancelled) return;
        const d = doc as Record<string, unknown>;
        const k: RunKnowledge = {
          citations: parseCitations(d.knowledge_citations),
          sourcesUsed: parseSourcesUsed(d.knowledge_sources_used),
          skipped: parseSkipped(d.knowledge_sources_skipped),
          chunksInjected: typeof d.chunks_injected === 'number' ? d.chunks_injected : 0,
        };
        setData(k.citations.length || k.sourcesUsed.length || k.skipped.length ? k : null);
      })
      .catch(() => !cancelled && setData(null))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [runId, enabled]);
  return { data, loading };
}
