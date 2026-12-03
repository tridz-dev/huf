import { citedNumbers } from './linkCitations';
import { CITE_PREFIX } from './linkCitations';
import type { Citation } from './citations';

/** Numbers of the passages that count as cited: the server's `cited` flag (C-2) when present, else `[n]` markers in the answer. */
export function citedSet(citations: Citation[], response?: string): Set<number> {
  const marker = citedNumbers(response, citations.map((c) => c.n));
  return new Set(citations.filter((c) => (typeof c.cited === 'boolean' ? c.cited : marker.includes(c.n))).map((c) => c.n));
}

export const isCitedByFilename = (c: Citation): boolean => c.cited === true && c.cited_via === 'filename';

/** Cited passages first (original order kept), then the rest. */
export function splitCited(citations: Citation[], response?: string): { cited: Citation[]; rest: Citation[] } {
  const set = citedSet(citations, response);
  return { cited: citations.filter((c) => set.has(c.n)), rest: citations.filter((c) => !set.has(c.n)) };
}

/** Reads `answer_sources_tail` from message metadata (object or JSON string). Never throws. */
export function hasSourcesTail(metadata: unknown): boolean {
  let m = metadata;
  if (typeof m === 'string') {
    try { m = JSON.parse(m); } catch { return false; }
  }
  return !!m && typeof m === 'object' && (m as Record<string, unknown>).answer_sources_tail === true;
}

/** Drops a trailing renumbered "Sources:" list (server-flagged), keeping the answer body. */
export function stripSourcesTail(text: string): string {
  return text.replace(/\n+(?:#{1,6}\s*)?(?:\*\*)?Sources:?(?:\*\*)?:?[ \t]*(?:\n[ \t]*(?:[-*+]|\d+[.)]|\[\d+\])[^\n]*)+\s*$/i, '').trimEnd();
}

const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Appends a pill link after the first prose mention of each filename-cited document's title. */
export function linkFilenameCitations(text: string, citations: Citation[]): string {
  const targets = citations.filter(isCitedByFilename).filter((c) => c.title);
  if (!targets.length) return text;
  let done = new Set<number>();
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`|\[[^\]]*\]\([^)]*\))/g)
    .map((part, i) => {
      if (i % 2 === 1) return part;
      let out = part;
      for (const c of targets) {
        if (done.has(c.n)) continue;
        const re = new RegExp(`(?<![\\w\\[])${esc(c.title)}(?![\\w\\]])(?!\\s*\\[\\d)`);
        if (re.test(out)) { out = out.replace(re, (m) => `${m} [${c.n}](${CITE_PREFIX}${c.n})`); done = new Set(done).add(c.n); }
      }
      return out;
    })
    .join('');
}
