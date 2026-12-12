// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { unified } from 'unified';
import remarkParse from 'remark-parse';
import remarkMath from 'remark-math';
import remarkRehype from 'remark-rehype';
import rehypeSanitize from 'rehype-sanitize';
import rehypeKatex from 'rehype-katex';
import { toHtml } from 'hast-util-to-html';
import { markdownSanitizeSchema, normalizeMath } from './markdownMath';

async function render(md: string): Promise<string> {
  const processor = unified()
    .use(remarkParse)
    .use(remarkMath, { singleDollarTextMath: true })
    .use(remarkRehype)
    .use(rehypeSanitize, markdownSanitizeSchema)
    .use(rehypeKatex);
  const tree = await processor.run(processor.parse(normalizeMath(md)));
  return toHtml(tree as never);
}

describe('normalizeMath', () => {
  it('converts \\(..\\) and \\[..\\]', () => {
    expect(normalizeMath('a \\(x_1\\) b')).toBe('a $x_1$ b');
    expect(normalizeMath('\\[a+b\\]')).toContain('$$\na+b\n$$');
  });
  it('escapes currency dollars but keeps real math', () => {
    expect(normalizeMath('costs $5 and $10')).toBe('costs \\$5 and \\$10');
    expect(normalizeMath('so $a^2$ here')).toBe('so $a^2$ here');
  });
  it('leaves code untouched', () => {
    const md = '```\n$x$ and $5\n```\n`$y`';
    expect(normalizeMath(md)).toBe(md);
  });
});

describe('math pipeline', () => {
  it('renders display math in display mode', async () => {
    const html = await render('$$E = mc^2$$');
    expect(html).toContain('katex-display');
    expect(html).toContain('class="katex"');
  });
  it('renders inline $..$ and \\(..\\)', async () => {
    const html = await render('inline $a^2$ and \\(x_1\\)');
    expect(html.match(/class="katex"/g)?.length).toBe(2);
    expect(html).not.toContain('katex-display');
  });
  it('does not typeset prices', async () => {
    const html = await render('costs $5 and $10');
    expect(html).not.toContain('katex');
  });
});
