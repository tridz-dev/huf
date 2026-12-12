// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { renderToString } from 'react-dom/server';
import { createElement } from 'react';
import { readFileSync } from 'node:fs';
import { MessageResponse } from './message';
import { fromHtml } from 'hast-util-from-html';

// Visible text from parsed HTML, skipping the MathML copy that katex.css clips.
function visibleText(markup: string): string {
  const parts: string[] = [];
  type HastLike = { type: string; value?: string; properties?: { className?: unknown }; children?: HastLike[] };
  const walk = (node: HastLike) => {
    const cls = node?.properties?.className;
    if (Array.isArray(cls) && cls.includes('katex-mathml')) return;
    if (node.type === 'text' && node.value) parts.push(node.value);
    for (const child of node.children ?? []) walk(child);
  };
  walk(fromHtml(markup, { fragment: true }) as unknown as HastLike);
  return parts.join('');
}

function html(md: string): string {
  return renderToString(createElement(MessageResponse, { mode: 'static' }, md));
}

describe('MessageResponse real pipeline (streamdown + sanitize + katex)', () => {
  it('keeps katex markup and renders the formula once', () => {
    const out = html('Energy: $E=mc^2$ done');
    expect(out).toContain('class="katex"');
    expect(out).toContain('katex-html');
    // MathML must not be a visible second copy: either absent or hidden by katex css (.katex-mathml is clipped).
    const visible = visibleText(out);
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
