import type { AttachableSource } from '@/components/agent/knowledge/useAttachableSources';

export type PaletteDot = 'ready' | 'attention' | 'error' | 'off';

export interface SourceHit {
  name: string;
  label: string;
  dot: PaletteDot;
  status: string;
}

const MIN_QUERY = 2;
const MAX_HITS = 5;

/** `/knowledge support` -> { query: 'support' }. Plain `/knowledge` -> { query: '' }. Anything else -> null. */
export function parseKnowledgeCommand(input: string): { query: string } | null {
  const m = /^\s*\/knowledge(?:\s+(.*))?$/i.exec(input);
  return m ? { query: (m[1] ?? '').trim() } : null;
}

export function sourceStatus(s: AttachableSource): Pick<SourceHit, 'dot' | 'status'> {
  const n = s.counts.indexed;
  switch (s.health) {
    case 'ready': return { dot: 'ready', status: `${n} ${n === 1 ? 'doc' : 'docs'} ready` };
    case 'updating': {
      const pct = s.counts.total ? Math.round((s.counts.indexed / s.counts.total) * 100) : 0;
      return { dot: 'attention', status: `Indexing ${pct}%` };
    }
    case 'attention': return { dot: 'attention', status: `${s.counts.failed} unreadable` };
    case 'broken': return { dot: 'error', status: 'Not working' };
    case 'paused': return { dot: 'off', status: 'Paused' };
    default: return { dot: 'off', status: 'No documents yet' };
  }
}

/** Sources whose name contains the query (case-insensitive), best first: prefix matches, then the rest. */
export function matchSources(sources: AttachableSource[], query: string): SourceHit[] {
  const q = query.trim().toLowerCase();
  if (q.length < MIN_QUERY) return [];
  const hits = sources.filter((s) => `${s.label} ${s.name}`.toLowerCase().includes(q));
  hits.sort((a, b) => Number(b.label.toLowerCase().startsWith(q)) - Number(a.label.toLowerCase().startsWith(q)) || a.label.localeCompare(b.label));
  return hits.slice(0, MAX_HITS).map((s) => ({ name: s.name, label: s.label, ...sourceStatus(s) }));
}

/** Show the "New knowledge source" action when the query reads like a knowledge term or a source matched. */
export function isKnowledgeTerm(query: string, hitCount: number): boolean {
  return hitCount > 0 || /(knowledge|source|document|docs?\b|library|rag)/i.test(query);
}
