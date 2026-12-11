import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const css = readFileSync(join(__dirname, '../../../../index.css'), 'utf8');

function block(selector: string): string {
  const start = css.indexOf(selector + ' {');
  const end = css.indexOf('\n  }', start);
  return css.slice(start, end);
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

describe('canvas grey text contrast', () => {
  const themes: Record<string, string> = { light: ':root', dark: '[data-theme="midnight"]' };
  for (const [name, selector] of Object.entries(themes)) {
    it(`${name}: steel and steel-soft text reach 4.5:1 on paper and panel`, () => {
      const b = block(selector);
      const paper = token(b, 'paper');
      const panel = token(b, 'panel');
      for (const fg of ['steel', 'steel-soft-ink']) {
        expect(ratio(token(b, fg), paper), `${fg} on paper`).toBeGreaterThanOrEqual(4.5);
        expect(ratio(token(b, fg), panel), `${fg} on panel`).toBeGreaterThanOrEqual(4.5);
      }
    });
  }
});
