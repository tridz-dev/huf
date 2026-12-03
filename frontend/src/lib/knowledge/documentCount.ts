/**
 * One way to count a source's documents on the library card, the source header and the agent page:
 * "N ready" (indexed and searchable) plus "M skipped" when some files were set aside. Skipped files are
 * never folded into the ready number.
 */
export interface DocumentCounts {
  total: number;
  skipped: number;
  /** Indexed documents; the source page calls this `ready`, the library and agent pages `indexed`. */
  ready?: number;
  indexed?: number;
}

export function readyCount(c: DocumentCounts): number {
  return c.ready ?? c.indexed ?? Math.max(0, c.total - c.skipped);
}

export function documentCountLabel(c: DocumentCounts): string {
  const ready = readyCount(c);
  const parts = [`${ready.toLocaleString()} ready`];
  if (c.skipped > 0) parts.push(`${c.skipped.toLocaleString()} skipped`);
  return parts.join(' · ');
}
