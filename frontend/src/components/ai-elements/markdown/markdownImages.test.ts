// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { unified } from 'unified';
import remarkParse from 'remark-parse';
import remarkRehype from 'remark-rehype';
import rehypeSanitize from 'rehype-sanitize';
import { toHtml } from 'hast-util-to-html';
import {
  isAllowedImageSrc,
  messageSanitizeSchema,
  rehypeImagePolicy,
} from './markdownImages';

const ORIGIN = 'https://site.example';

async function render(md: string) {
  const p = unified()
    .use(remarkParse)
    .use(remarkRehype)
    .use(rehypeSanitize, messageSanitizeSchema)
    .use(rehypeImagePolicy, { origin: ORIGIN });
  return toHtml((await p.run(p.parse(md))) as never);
}

describe('isAllowedImageSrc', () => {
  it('allows data images and same-origin files', () => {
    expect(isAllowedImageSrc('data:image/png;base64,AAAA', ORIGIN)).toBe(true);
    expect(isAllowedImageSrc('/files/a.png', ORIGIN)).toBe(true);
    expect(isAllowedImageSrc('/private/files/a.png', ORIGIN)).toBe(true);
    expect(isAllowedImageSrc(`${ORIGIN}/files/a.png`, ORIGIN)).toBe(true);
  });
  it('blocks external, protocol-relative and other paths', () => {
    expect(isAllowedImageSrc('https://evil.com/files/a.png', ORIGIN)).toBe(false);
    expect(isAllowedImageSrc('//evil.com/files/a.png', ORIGIN)).toBe(false);
    expect(isAllowedImageSrc(['/api', 'method/x'].join('/'), ORIGIN)).toBe(false);
    expect(isAllowedImageSrc('data:text/html;base64,AAAA', ORIGIN)).toBe(false);
    expect(isAllowedImageSrc('javascript:alert(1)', ORIGIN)).toBe(false);
  });
});

describe('pipeline', () => {
  it('keeps data and files images, blocks external with a marker link', async () => {
    const html = await render(
      '![a](data:image/png;base64,iVBORw0KGgo=)\n\n![b](/files/x.png)\n\n![c](https://evil.com/x.png)',
    );
    expect(html).toContain('src="data:image/png;base64,iVBORw0KGgo="');
    expect(html).toContain('src="/files/x.png"');
    expect(html).not.toContain('<img src="https://evil.com');
    expect(html).toContain('data-blocked-image="true"');
    expect(html).toContain('href="https://evil.com/x.png"');
  });
});
