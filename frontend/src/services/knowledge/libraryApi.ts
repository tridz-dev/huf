import { call } from '@/lib/frappe-sdk';
import { getKnowledgeSources } from '@/services/knowledgeApi';
import type { SourceHealth, InputCounts } from '@/components/agent/knowledge/sourceHealth';
import type { KnowledgeSourceDoc } from '@/types/knowledge.types';

export type LibrarySort = 'attention' | 'name' | 'recent';

export interface LibraryRow extends KnowledgeSourceDoc {
  health: SourceHealth;
  counts: InputCounts;
  /** Plain-language reason line from the server; empty when there is nothing to say. */
  reason: string;
}

export interface LibrarySummary extends Record<SourceHealth, number> {
  total: number;
}

export interface LibraryPage {
  items: LibraryRow[];
  total: number;
  hasMore: boolean;
  summary: LibrarySummary;
}

export interface LibraryQuery {
  search?: string;
  health?: SourceHealth | 'all';
  sort?: LibrarySort;
  start?: number;
  limit?: number;
}

/** Library list with server-side filter, sort and honest summary counts. */
export async function getLibrary(q: LibraryQuery): Promise<LibraryPage> {
  const res = (await call.get('huf.ai.knowledge.api.library.get_library', {
    search: q.search ?? '',
    health: q.health ?? 'all',
    sort: q.sort ?? 'attention',
    start: q.start ?? 0,
    limit: q.limit ?? 20,
  })) as { message?: Record<string, unknown> } & Record<string, unknown>;
  const m = (res.message ?? res) as {
    items: LibraryRow[];
    total: number;
    has_more: boolean;
    summary: LibrarySummary;
  };
  return { items: m.items, total: m.total, hasMore: m.has_more, summary: m.summary };
}

/** True when a source with this exact name (case-insensitive) already exists. */
export async function knowledgeSourceNameExists(name: string): Promise<boolean> {
  const wanted = name.trim().toLowerCase();
  if (!wanted) return false;
  const res = await getKnowledgeSources({ search: name.trim(), limit: 50 });
  return res.items.some(
    (s) => (s.source_name || s.name).trim().toLowerCase() === wanted || s.name.toLowerCase() === wanted,
  );
}
