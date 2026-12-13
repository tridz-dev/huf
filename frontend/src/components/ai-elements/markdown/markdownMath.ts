/**
 * Math helpers for assistant markdown.
 *
 * - `normalizeMath` rewrites LaTeX-style delimiters (`\(..\)`, `\[..\]`) to the
 *   `$..$` / `$$..$$` forms remark-math understands, puts stand-alone `$$..$$`
 *   on their own lines so they render as display math, and escapes `$` that
 *   cannot open/close inline math (prices like "$5 and $10") because
 *   single-dollar math is enabled.
 * - `markdownSanitizeSchema` extends the default rehype-sanitize schema so the
 *   `math-inline` / `math-display` classes survive sanitising. Without them
 *   rehype-katex renders display math in inline mode.
 *
 * Fenced code blocks and inline code spans are never touched.
 */
import { defaultSchema } from 'rehype-sanitize';
import type { Options as SanitizeSchema } from 'rehype-sanitize';

const FENCE_RE = /^ {0,3}(`{3,}|~{3,})/;

/** Split markdown into [text, isCode] segments for fenced blocks. */
function splitFences(md: string): Array<[string, boolean]> {
  const lines = md.split('\n');
  const segs: Array<[string[], boolean]> = [];
  let buf: string[] = [];
  let fence: string | null = null;
  const flush = (code: boolean) => {
    if (buf.length) segs.push([buf, code]);
    buf = [];
  };
  for (const line of lines) {
    const m = FENCE_RE.exec(line);
    if (fence === null) {
      if (m) {
        flush(false);
        fence = m[1];
      }
      buf.push(line);
    } else {
      buf.push(line);
      if (m && m[1][0] === fence[0] && m[1].length >= fence.length && line.trim() === m[1]) {
        flush(true);
        fence = null;
      }
    }
  }
  flush(fence !== null);
  return segs.map(([ls, code], i) => [ls.join('\n') + (i < segs.length - 1 ? '\n' : ''), code]);
}

const INLINE_CODE_RE = /(`+)[\s\S]*?\1/g;

// One token per match: escaped dollar | valid inline math | stray dollar.
// Valid inline math follows pandoc rules: no space after the opening `$`, no
// space before the closing `$`, and the closing `$` is not followed by a digit.
const DOLLAR_RE = /(\\\$)|(\$(?![\s$])(?:\\.|[^$\\\n])*?[^\s\\$]\$(?![\d$]))|(\$)/g;

function escapeStrayDollars(text: string): string {
  return text.replace(DOLLAR_RE, (_m, esc, math, stray) => (stray ? '\\$' : esc || math));
}

function normalizeProse(text: string): string {
  // \[ .. \] -> display block, \( .. \) -> inline.
  const t = text
    .replace(/\\\[([\s\S]+?)\\\]/g, (_m, body: string) => `\n\n$$\n${body.trim()}\n$$\n\n`)
    .replace(/\\\(([\s\S]+?)\\\)/g, (_m, body: string) => `$${body.trim()}$`);

  // Protect $$..$$ spans; stray-dollar escaping applies to everything else.
  return t
    .split(/(\$\$[\s\S]+?\$\$)/g)
    .map((part, i) => {
      if (i % 2 === 1) {
        // Single-line $$..$$ becomes its own display block.
        return part.includes('\n') ? part : `\n\n$$\n${part.slice(2, -2).trim()}\n$$\n\n`;
      }
      return escapeStrayDollars(part);
    })
    .join('');
}

export function normalizeMath(md: string): string {
  if (!md || (!md.includes('$') && !md.includes('\\(') && !md.includes('\\['))) return md;
  return splitFences(md)
    .map(([seg, isCode]) => {
      if (isCode) return seg;
      const codes: string[] = [];
      const masked = seg.replace(INLINE_CODE_RE, (m) => {
        codes.push(m);
        return `\u0000${codes.length - 1}\u0000`;
      });
      return normalizeProse(masked).replace(/\u0000(\d+)\u0000/g, (_m, i) => codes[Number(i)]);
    })
    .join('');
}

type AttrList = NonNullable<NonNullable<SanitizeSchema['attributes']>[string]>;

const withMathClass = (existing: AttrList | undefined, ...classes: string[]): AttrList => [
  ...(existing ?? []),
  ['className', ...classes],
];

export const markdownSanitizeSchema: SanitizeSchema = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    code: withMathClass(defaultSchema.attributes?.code, 'math-inline', 'math-display'),
    div: withMathClass(defaultSchema.attributes?.div, 'math', 'math-display'),
    span: withMathClass(defaultSchema.attributes?.span, 'math', 'math-inline'),
  },
};
