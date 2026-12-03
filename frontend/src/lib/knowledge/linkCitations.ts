/**
 * Turn `[n]` markers in an answer into `[n](#huf-cite-n)` links so the markdown renderer can show a pill.
 * Only numbers that exist in the run's citations are linked; code spans, fenced code and existing links are left alone.
 */
export const CITE_PREFIX = '#huf-cite-';

export function linkCitations(text: string, known: number[]): string {
  if (!known.length) return text;
  const ok = new Set(known);
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`|\[[^\]]*\]\([^)]*\))/g)
    .map((part, i) => (i % 2 === 1 ? part : part.replace(/\[(\d{1,3})\](?!\()/g, (m, n) => (ok.has(Number(n)) ? `[${n}](${CITE_PREFIX}${n})` : m))))
    .join('');
}

/** Distinct citation numbers referenced in `text`, in order of first use. */
export function citedNumbers(text: string | undefined, known: number[]): number[] {
  if (!text) return [];
  const ok = new Set(known);
  const out: number[] = [];
  const prose = text.split(/(```[\s\S]*?```|`[^`\n]*`|\[[^\]]*\]\([^)]*\))/g).filter((_, i) => i % 2 === 0).join('\n');
  for (const m of prose.matchAll(/\[(\d{1,3})\](?!\()/g)) {
    const n = Number(m[1]);
    if (ok.has(n) && !out.includes(n)) out.push(n);
  }
  return out;
}
