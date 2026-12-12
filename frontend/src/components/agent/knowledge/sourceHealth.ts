import type { KnowledgeSourceDoc } from '@/types/knowledge.types';

export type SourceHealth = 'ready' | 'updating' | 'attention' | 'empty' | 'broken' | 'paused';

export interface InputCounts {
  total: number;
  indexed: number;
  pending: number;
  failed: number;
  /** Not an error: we could not use the document (no text, too large, duplicate). */
  skipped: number;
}

export const EMPTY_COUNTS: InputCounts = { total: 0, indexed: 0, pending: 0, failed: 0, skipped: 0 };

export const HEALTH_LABEL: Record<SourceHealth, string> = {
  ready: 'Ready',
  updating: 'Updating',
  attention: 'Needs attention',
  empty: 'Empty',
  broken: 'Not working',
  paused: 'Paused',
};

export const HEALTH_HINT: Record<SourceHealth, string> = {
  ready: 'Agents can search this.',
  updating: 'Adding documents. You can still search what is ready.',
  attention: 'Some documents could not be read.',
  empty: 'Add documents to get started.',
  broken: 'Search is unavailable. Open the source to see why.',
  paused: 'Turned off. Agents cannot use it.',
};

export const HEALTH_BADGE: Record<SourceHealth, 'pill-success' | 'pill-info' | 'pill-warning' | 'pill-neutral' | 'pill-danger'> = {
  ready: 'pill-success',
  updating: 'pill-info',
  attention: 'pill-warning',
  empty: 'pill-neutral',
  broken: 'pill-danger',
  paused: 'pill-neutral',
};

/**
 * Fold per-status Knowledge Input rows into the numbers the health model needs.
 * `total` counts every row, Skipped included, so it matches the source page and
 * `countFromStatusRows` (import/ingestionLabels.ts).
 */
export function foldCounts(rows: Array<{ status: string; count: number }>): InputCounts {
  const c = { ...EMPTY_COUNTS };
  for (const r of rows) {
    c.total += r.count;
    if (r.status === 'Skipped') c.skipped += r.count;
    else if (r.status === 'Indexed') c.indexed += r.count;
    else if (r.status === 'Pending' || r.status === 'Processing') c.pending += r.count;
    else if (r.status === 'Error') c.failed += r.count;
  }
  return c;
}

export interface HealthInput {
  disabled: boolean;
  status?: string | null;
  total: number;
  ready: number;
  failed: number;
  inProgress: number;
  activeIngestion?: boolean;
}

/** Single source of truth for the source health rules. */
export function evaluateHealth(i: HealthInput): SourceHealth {
  if (i.disabled) return 'paused';
  // Only a source-level error that no failed document explains; otherwise search still runs over ready documents.
  if (i.status === 'Error' && i.failed === 0) return 'broken';
  if (i.activeIngestion || i.inProgress > 0 || i.status === 'Indexing' || i.status === 'Rebuilding') return 'updating';
  if (i.total === 0) return 'empty';
  if (i.failed > 0) return 'attention';
  return i.ready > 0 ? 'ready' : 'empty';
}

export function computeHealth(
  source: Pick<KnowledgeSourceDoc, 'status' | 'disabled'>,
  counts: InputCounts,
): SourceHealth {
  return evaluateHealth({
    disabled: !!source.disabled,
    status: source.status,
    total: counts.total,
    ready: counts.indexed,
    failed: counts.failed,
    inProgress: counts.pending,
  });
}

/**
 * Updating and Needs-attention sources can be attached: whatever is indexed is
 * searchable. Broken, empty and paused sources stay blocked.
 */
export function isAttachable(health: SourceHealth): boolean {
  return health === 'ready' || health === 'updating' || health === 'attention';
}

export function searchMethodLabel(knowledgeType: string): string {
  if (knowledgeType === 'sqlite_fts') return 'Keyword search';
  if (knowledgeType === 'sqlite_hybrid') return 'Keyword and meaning search';
  return 'Meaning-based search';
}
