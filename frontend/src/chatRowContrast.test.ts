import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const css = readFileSync(join(__dirname, 'index.css'), 'utf8');

function block(selector: string): string {
  const start = css.indexOf(selector + ' {');
  return css.slice(start, css.indexOf('\n  }', start));
}
const token = (b: string, name: string) => b.match(new RegExp(`--${name}:\\s*(#[0-9A-Fa-f]{6})`))?.[1] as string;
const lum = (hex: string) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a: string, b: string) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

// text-steel-soft renders with --steel-soft-ink; rows sit on hover/selected fills (selected = --line).
describe('secondary text on chat row and bubble fills', () => {
  const themes: Record<string, string> = { light: ':root', dark: '[data-theme="midnight"]' };
  for (const [name, selector] of Object.entries(themes)) {
    it(`${name}: steel-soft text reaches 4.5:1 on row hover, row selected and bubble`, () => {
      const b = block(selector);
      const fg = token(b, 'steel-soft-ink');
      for (const [label, bg] of [
        ['row hover', token(b, 'chat-row-hover')],
        ['row selected (--line)', token(b, 'line')],
        ['bubble', token(b, 'chat-bubble')],
      ] as const) {
        expect(ratio(fg, bg), `steel-soft on ${label}`).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
});
