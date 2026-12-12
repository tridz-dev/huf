/** One plain sentence for the embedding usage of a source; empty when nothing was recorded. */
export function formatEmbeddingUsage(tokens?: number | null, cost?: number | null): string {
  const t = Math.round(tokens ?? 0);
  if (t <= 0) return '';
  const base = `${t.toLocaleString('en-US')} tokens used for indexing`;
  const c = cost ?? 0;
  if (c <= 0) return base;
  return `${base}, about $${c < 0.01 ? c.toFixed(4) : c.toFixed(2)}`;
}
