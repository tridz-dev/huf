// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { renderToString } from 'react-dom/server';
import { createElement } from 'react';
import { readFileSync } from 'node:fs';
import { MessageResponse } from './message';

function html(md: string): string {
  return renderToString(createElement(MessageResponse, { mode: 'static' }, md));
}

describe('MessageResponse real pipeline (streamdown + sanitize + katex)', () => {
  it('keeps katex markup and renders the formula once', () => {
    const out = html('Energy: $E=mc^2$ done');
    expect(out).toContain('class="katex"');
    expect(out).toContain('katex-html');
    // MathML must not be a visible second copy: either absent or hidden by katex css (.katex-mathml is clipped).
    const visible = out
      .replace(/<span class="katex-mathml">[\s\S]*?<\/span><span class="katex-html"/g, '<span class="katex-html"')
      .replace(/<[^>]+>/g, '');
    expect(visible.match(/mc/g)?.length).toBe(1);
    expect(out).not.toContain('E = mc^2E');
    // The MathML copy carries the class that katex.css clips; without it the text shows twice.
    expect(out).toContain('class="katex-mathml"');
    const css = readFileSync('node_modules/katex/dist/katex.min.css', 'utf8');
    expect(css).toMatch(/\.katex \.katex-mathml\{[^}]*clip/);
  });
  it('renders display math with katex-display', () => {
    const out = html('$$E = mc^2$$');
    expect(out).toContain('katex-display');
    expect(out).toContain('class="katex"');
  });
});
