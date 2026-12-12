/**
 * TypeScript mirror of huf/ai/knowledge/citations/postcheck.py (keep them in step).
 * Both are tested against src/test-fixtures/citation-postcheck-golden.json so they cannot drift.
 *
 * Repairs a final answer against the run's citations: renumbered markers, the model's own
 * Sources list, file names used instead of markers. Code spans and links are never touched.
 */
export interface AnswerCitation { n: number; title?: string | null }
export interface NormalizedAnswer {
  text: string;
  cited: number[];
  citedVia: 'marker' | 'filename' | null;
  stripped: number[];
  mapped: Record<number, number>;
  droppedSources: boolean;
}

const W = '[\\p{L}\\p{N}_]';
const MARKER = /\[(\d{1,3})\](?!\()/g;
const HEADING = /^[ \t]*(?:#{1,6}[ \t]*)?[*_]*[ \t]*(?:sources?|references?)[ \t]*[*_]*[ \t]*:?[ \t]*[*_]*[ \t]*$/gim;
const BULLET = /^[ \t]*[-*•][ \t]+\S/;
const NUMBERED = /^[ \t]*(?:[-*•][ \t]+)?(?:\[(\d{1,3})\]|(\d{1,3})[.)])/;
const FENCE = /^[ \t]*(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:^[ \t]*\1[ \t]*$|$(?![\s\S]))/gm;
const INLINE = /(?<!`)(`+)(?!`)([^\n]+?)(?<!`)\1(?!`)/g;
const LINK = /\[[^[\]\n]*\]\([^)\n]*\)/g;
const EXT = /\.[A-Za-z0-9]{1,5}$/;
const HOLE = /\ue000(\d+)\ue001/g;
// A title only counts as a whole token: not glued to word characters, path or hyphen parts.
const L = `(?<!${W}|[/@.-])`;
const R = `(?!${W}|[/@-])(?!\\.${W})`;

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function mask(text: string, patterns: RegExp[], held: string[], unwrap?: Set<string>): string {
  let out = text;
  for (const p of patterns) {
    out = out.replace(p, (whole: string, _g1: string, inner?: string) => {
      if (p === INLINE && unwrap && typeof inner === 'string' && unwrap.has(inner.trim().toLowerCase())) return inner.trim();
      held.push(whole);
      return `\ue000${held.length - 1}\ue001`;
    });
  }
  return out;
}

function unmask(text: string, held: string[]): string {
  let out = text;
  for (let i = 0; i < 2; i += 1) out = out.replace(HOLE, (_m, i2: string) => held[Number(i2)]);
  return out;
}

function firstNByTitle(citations: AnswerCitation[]): Map<string, number> {
  const out = new Map<string, number>();
  for (const c of citations) {
    const title = (c.title || '').trim();
    if (title && !out.has(title.toLowerCase())) out.set(title.toLowerCase(), Number(c.n));
  }
  return out;
}

const strong = (title: string) => EXT.test(title) || [...title].length >= 6;

function lineTitles(line: string, byTitle: Map<string, number>): string[] {
  const low = line.toLowerCase().replace(/`/g, '');
  const entry = low
    .replace(/^[\s\-*•]*(?:\[\d{1,3}\]|\d{1,3}[.)])?[\s\-*•]*/, '')
    .trim()
    .replace(/^[ \t.*_"']+|[ \t.*_"']+$/g, '');
  const out: string[] = [];
  for (const title of byTitle.keys()) {
    const hit = strong(title) ? new RegExp(L + escape(title) + R, 'u').test(low) : entry === title;
    if (hit) out.push(title);
  }
  return out;
}

const isItem = (line: string, byTitle: Map<string, number>) => NUMBERED.test(line) || BULLET.test(line) || lineTitles(line, byTitle).length > 0;

function mapsToCitation(line: string, byTitle: Map<string, number>, known: Set<number>): boolean {
  const num = NUMBERED.exec(line);
  if (num && known.has(Number(num[1] || num[2]))) return true;
  return lineTitles(line, byTitle).length > 0;
}

function splitSourcesTail(text: string, byTitle: Map<string, number>, known: Set<number>): { body: string; tail: string[] | null } {
  const matches = [...text.matchAll(HEADING)];
  if (!matches.length) return { body: text, tail: null };
  const m = matches[matches.length - 1];
  const start = m.index ?? 0;
  const lines = text.slice(start + m[0].length).split(/\r?\n/).filter((ln) => ln.trim());
  if (!lines.length || !lines.every((ln) => isItem(ln, byTitle))) return { body: text, tail: null };
  if (!lines.some((ln) => mapsToCitation(ln, byTitle, known))) return { body: text, tail: null };
  return { body: text.slice(0, start).trimEnd().replace(/-+$/, '').trimEnd(), tail: lines };
}

function listMap(lines: string[], byTitle: Map<string, number>): Map<number, number> {
  const mapping = new Map<number, number>();
  for (const ln of lines) {
    const num = NUMBERED.exec(ln);
    if (!num) continue;
    const hits = lineTitles(ln, byTitle);
    if (hits.length) mapping.set(Number(num[1] || num[2]), byTitle.get(hits[0]) as number);
  }
  return mapping;
}

function titleRefs(body: string, byTitle: Map<string, number>): { text: string; used: number[] } {
  const held: string[] = [];
  let masked = mask(body, [FENCE, LINK], held);
  masked = mask(masked, [INLINE], held, new Set(byTitle.keys()));
  const used: number[] = [];
  for (const [title, n] of byTitle) {
    const t = L + escape(title) + R;
    const alts = [`(?<!${W})sources?:[ \\t]*\`?${t}\`?`, `["\u201c\u2018']${t}["\u201d\u2019']`];
    if (EXT.test(title)) alts.push(`\`?${t}\`?`);
    const bare = new RegExp(alts.join('|'), 'giu');
    let next = masked;
    if (strong(title)) next = masked.replace(new RegExp(`[\\[(][^\\[\\]()\\n]*${t}[^\\[\\]()\\n]*[\\])]`, 'giu'), `[${n}]`);
    if (next === masked) next = masked.replace(bare, `[${n}]`);
    if (next !== masked) { masked = next; used.push(n); }
  }
  return { text: unmask(masked, held), used };
}

export function normalizeAnswer(input: string | null | undefined, citations: AnswerCitation[]): NormalizedAnswer {
  const text = input || '';
  const known = new Set(citations.map((c) => Number(c.n)));
  const byTitle = firstNByTitle(citations);
  const held: string[] = [];
  const masked = mask(text, [FENCE, INLINE], held);
  const { body, tail } = splitSourcesTail(masked, byTitle, known);
  const mapping = tail ? listMap(tail, byTitle) : new Map<number, number>();
  const stripped: number[] = [];
  let cited: number[] = [];
  let fixed = body.replace(MARKER, (_m, d: string) => {
    const n = Number(d);
    const target = mapping.get(n) ?? (known.has(n) ? n : null);
    if (target === null) { stripped.push(n); return ''; }
    if (!cited.includes(target)) cited.push(target);
    return `[${target}]`;
  });
  if (stripped.length) fixed = fixed.replace(/[ \t]+([.,;:!?])/g, '$1');
  fixed = unmask(fixed, held);
  let via: 'marker' | 'filename' = 'marker';
  if (!cited.length && byTitle.size) {
    const r = titleRefs(fixed, byTitle);
    fixed = r.text;
    cited = r.used;
    via = 'filename';
  }
  const mapped: Record<number, number> = {};
  for (const [k, v] of mapping) if (k !== v) mapped[k] = v;
  return {
    text: tail !== null || stripped.length || cited.length ? fixed : text,
    cited,
    citedVia: cited.length ? via : null,
    stripped,
    mapped,
    droppedSources: tail !== null,
  };
}
