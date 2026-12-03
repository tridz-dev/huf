/**
 * Turn `[n]` markers in an answer into `[n](#huf-cite-n)` links so the markdown renderer can show a pill.
 * Only numbers that exist in the run's citations are linked; code spans, fenced code and existing links are left alone.
 */
export const CITE_PREFIX = '#huf-cite-';

/** U+2060: forbids a line break at its position. */
export const WORD_JOINER = '\u2060';

export function linkCitations(text: string, known: number[]): string {
  if (!known.length) return text;
  const ok = new Set(known);
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`|\[[^\]]*\]\([^)]*\))/g)
    .map((part, i) => (i % 2 === 1 ? part : part.replace(/(\s?)\[(\d{1,3})\](?!\()/g, (m, sp, n) => (ok.has(Number(n)) ? `${sp}[${n}](${CITE_PREFIX}${n})` : m))))
    .join('')
    // A marker the model put on its own line (after a line or paragraph break) would render as a separate block
    // under the answer. Pull it back onto the end of the preceding text line so it stays inline.
    .replace(/(?<=[^\s`])[ \t]*\r?\n(?:[ \t]*\r?\n)*[ \t]*((?:\[\d{1,3}\]\(#huf-cite-\d+\)[ \t]*)+)(?=\r?\n|$)/g, (_m, markers: string) => ` ${markers.trimEnd()}`)
    // Keep the marker with the word before it: sentence punctuation goes in front of the marker and a word joiner
    // stops the line from breaking between them, so a marker or period never wraps onto a line of its own.
    .replace(/(?<=\S)[ \t]*((?:\[\d{1,3}\]\(#huf-cite-\d+\)[ \t]*)+)([.,;:!?]+)?/g, (_m, markers: string, punct?: string) =>
      punct ? `${punct}${WORD_JOINER}${markers.trimEnd()}` : `${WORD_JOINER}${markers}`);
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
