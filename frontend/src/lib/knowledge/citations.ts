/** Structured citation contract; mirrors huf/ai/knowledge/citations.py. */
export interface Citation {
  n: number;
  source: string;
  title: string;
  ref: string | null;
  score: number;
  snippet: string;
}

export interface SourceGroup {
  source: string;
  citations: Citation[];
}

/** Parse the JSON stored on Agent Run.knowledge_citations. Never throws. */
export function parseCitations(raw: unknown): Citation[] {
  let value: unknown = raw;
  if (typeof raw === 'string') {
    try {
      value = JSON.parse(raw);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(value)) return [];
  return value
    .filter((c): c is Record<string, unknown> => !!c && typeof c === 'object')
    .map((c, i) => ({
      n: typeof c.n === 'number' ? c.n : i + 1,
      source: String(c.source ?? ''),
      title: String(c.title ?? 'Untitled'),
      ref: c.ref == null ? null : String(c.ref),
      score: typeof c.score === 'number' ? c.score : 0,
      snippet: String(c.snippet ?? ''),
    }));
}

/** Parse knowledge_sources_used (JSON list of source names, or list of objects with a name). */
export function parseSourcesUsed(raw: unknown): string[] {
  let value: unknown = raw;
  if (typeof raw === 'string') {
    try {
      value = JSON.parse(raw);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(value)) return [];
  return value
    .map((s) => (typeof s === 'string' ? s : s && typeof s === 'object' ? String((s as Record<string, unknown>).name ?? (s as Record<string, unknown>).source ?? '') : ''))
    .filter(Boolean);
}

export function groupBySource(citations: Citation[]): SourceGroup[] {
  const map = new Map<string, Citation[]>();
  for (const c of citations) {
    const key = c.source || 'Unknown source';
    map.set(key, [...(map.get(key) ?? []), c]);
  }
  return [...map.entries()].map(([source, list]) => ({ source, citations: list }));
}

/** Short label for a citation trigger: hostname for URLs, otherwise the raw text. Never throws. */
export function citationLabel(source: string | undefined): string {
  if (!source) return 'unknown';
  try {
    return new URL(source).hostname;
  } catch {
    return source;
  }
}

/** Parse Agent Run.knowledge_sources_skipped: [{source, reason}]. Never throws. */
export function parseSkipped(raw: unknown): { source: string; reason: string }[] {
  let value: unknown = raw;
  if (typeof raw === 'string') {
    try {
      value = JSON.parse(raw);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(value)) return [];
  return value
    .filter((c): c is Record<string, unknown> => !!c && typeof c === 'object')
    .map((c) => ({ source: String(c.source ?? ''), reason: String(c.reason ?? 'Skipped.') }));
}
