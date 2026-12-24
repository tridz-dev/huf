import { useEffect, useState } from 'react';
import { db } from '@/lib/frappe-sdk';
import { doctype } from '@/data/doctypes';
import { parseCitations, parseSkipped, parseSourcesUsed, type Citation } from './citations';

export interface RunKnowledge {
  citations: Citation[];
  sourcesUsed: string[];
  chunksInjected: number;
  skipped: { source: string; reason: string }[];
  /** Agent that ran, so a caller can tell "answered without its sources" from "has no sources". */
  agent?: string;
  /** The answer text, used to count which citations were actually cited. */
  response?: string;
  /** The run was refused, failed or stopped: its text is an error message, not an answer. */
  failed?: boolean;
}

export const hasKnowledge = (k: RunKnowledge | null | undefined): boolean =>
  !!k && (k.citations.length > 0 || k.sourcesUsed.length > 0 || k.skipped.length > 0);

const cache = new Map<string, Promise<RunKnowledge | null>>();

function load(runId: string): Promise<RunKnowledge | null> {
  const hit = cache.get(runId);
  if (hit) return hit;
  const p = Promise.resolve(db.getDoc(doctype['Agent Run'], runId))
    .then((doc) => {
      const d = (doc ?? {}) as Record<string, unknown>;
      return {
        citations: parseCitations(d.knowledge_citations),
        sourcesUsed: parseSourcesUsed(d.knowledge_sources_used),
        skipped: parseSkipped(d.knowledge_sources_skipped),
        chunksInjected: typeof d.chunks_injected === 'number' ? d.chunks_injected : 0,
        agent: typeof d.agent === 'string' ? d.agent : undefined,
        response: typeof d.response === 'string' ? d.response : undefined,
        failed: d.status === 'Failed',
      } satisfies RunKnowledge;
    })
    .catch(() => { cache.delete(runId); return null; });
  cache.set(runId, p);
  return p;
}

/** Loads the knowledge provenance stored on an Agent Run (shared per run, so a message's pills and footer fetch once). */
export function useRunKnowledge(runId: string | undefined | null, enabled = true) {
  const [data, setData] = useState<RunKnowledge | null>(null);
  const [loading, setLoading] = useState(false);
  const [settledFor, setSettledFor] = useState<string | null>(null);
  useEffect(() => {
    if (!runId || !enabled) return;
    let cancelled = false;
    setLoading(true);
    load(runId).then((k) => { if (!cancelled) setData(k); }).finally(() => { if (!cancelled) { setLoading(false); setSettledFor(runId); } });
    return () => { cancelled = true; };
  }, [runId, enabled]);
  /** True once the load for this runId finished, whether it found knowledge, nothing, or failed. */
  return { data, loading, settled: !!runId && settledFor === runId };
}
