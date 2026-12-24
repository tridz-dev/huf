// @vitest-environment jsdom
import { act } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MERMAID_DARK, MERMAID_LIGHT, isDarkTheme, renderMessage } from '../deskai-render';
import { closeExpand } from '../expand';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

async function mount(md: string, opts = {}) {
  const el = document.createElement('div');
  document.body.appendChild(el);
  let handle!: ReturnType<typeof renderMessage>;
  await act(async () => {
    handle = renderMessage(el, md, opts);
  });
  await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
  return { el, handle };
}

afterEach(() => {
  closeExpand();
  document.body.innerHTML = '';
});

describe('renderMessage', () => {
  it('renders paragraphs, emphasis, lists and links with rel=noopener', async () => {
    const { el } = await mount('Hello **bold** and *it*\n\n- one\n- two\n\n[site](https://example.com)');
    expect(el.classList.contains('huf-dsr')).toBe(true);
    expect(el.querySelector('[data-streamdown="strong"], strong')?.textContent).toBe('bold');
    expect(el.querySelectorAll('li').length).toBe(2);
    const a = el.querySelector('a')!;
    expect(a.getAttribute('href')).toMatch(/^https:\/\/example\.com\/?$/);
    expect(a.getAttribute('rel')).toContain('noopener');
    expect(a.getAttribute('target')).toBe('_blank');
    expect(el.textContent).not.toContain('**');
  });

  it('renders GFM tables in a scroll wrapper with an Expand button', async () => {
    const { el } = await mount('| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |');
    const table = el.querySelector('table')!;
    expect(table.querySelectorAll('th').length).toBe(2);
    expect(table.querySelectorAll('td').length).toBe(4);
    const btn = el.querySelector<HTMLButtonElement>('.huf-dsr-expand-btn')!;
    expect(btn.getAttribute('aria-label')).toBe('Expand table');
    await act(async () => { btn.click(); });
    const dlg = document.body.querySelector('[role="dialog"]')!;
    expect(dlg.querySelector('table')?.querySelectorAll('td').length).toBe(4);
    expect(dlg.querySelector('.huf-dsr-expand-btn')).toBeNull();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(btn);
  });

  it('renders code fences and JSON blocks with text intact; short blocks have no Expand', async () => {
    const { el } = await mount('```json\n{"a": 1, "b": [1, 2]}\n```\n\n```python\nprint("hi")\n```');
    // Code blocks are a lazy chunk (React.lazy); in the full parallel CI run its import can take seconds, not mount()'s 50 ms.
    await act(async () => { await vi.waitFor(() => expect(el.querySelectorAll('pre').length).toBe(2), { timeout: 20000, interval: 100 }); });
    expect(el.textContent).toContain('"a": 1');
    expect(el.textContent).toContain('print("hi")');
    expect(el.querySelector('.huf-dsr-expand-btn')).toBeNull();
  }, 30000);

  it('adds Expand and Copy to large code blocks', async () => {
    const big = Array.from({ length: 30 }, (_, i) => `{"k${i}": ${i}}`).join('\n');
    const { el } = await mount('```json\n' + big + '\n```');
    await act(async () => { await new Promise((r) => setTimeout(r, 100)); });
    expect(el.querySelector('.huf-dsr-expand-btn')).toBeTruthy();
    expect(el.querySelector('[data-streamdown="code-block-copy-button"], .huf-dsr-code-copy')).toBeTruthy();
  });

  it('strips script, iframe, inline handlers and javascript: urls', async () => {
    const { el } = await mount(
      'before <script>window.__pwn = 1</script> <img src="/files/x.png" onerror="window.__pwn = 2">\n\n<iframe src="https://evil.test"></iframe>\n\n<a href="javascript:alert(1)">x</a>\n\n<div onclick="window.__pwn=3">d</div>',
    );
    expect(el.querySelector('script')).toBeNull();
    expect(el.querySelector('iframe')).toBeNull();
    expect(el.innerHTML).not.toMatch(/onerror|onclick/i);
    expect(el.innerHTML).not.toMatch(/javascript:/i);
    expect((window as unknown as { __pwn?: number }).__pwn).toBeUndefined();
  });

  it('renders same-origin images with Expand; blocks external images behind a click-to-load control', async () => {
    const { el } = await mount('![local](/files/a.png)\n\n![remote](https://tracker.test/p.png)');
    const imgs = el.querySelectorAll('img');
    expect(imgs.length).toBe(1);
    expect(imgs[0].getAttribute('src')).toBe('/files/a.png');
    expect(el.querySelector('.huf-dsr-expand-btn[aria-label="Expand image"]')).toBeTruthy();
    const blocked = el.querySelector('[data-testid="blocked-markdown-image"]')!;
    expect(blocked.textContent).toContain('click to load');
    expect(el.querySelector('img[src*="tracker.test"]')).toBeNull();
  });

  it('turns same-origin video links into a video element', async () => {
    const { el } = await mount('[clip](/files/demo.mp4)');
    const v = el.querySelector('video')!;
    expect(v.getAttribute('src')).toBe('/files/demo.mp4');
    expect(v.hasAttribute('controls')).toBe(true);
  });

  it('adds Expand to a rendered mermaid diagram (async SVG arrives after first paint)', async () => {
    // Real mermaid needs a layout engine jsdom lacks (and is a lazy chunk), so emulate its output node.
    const { el } = await mount('plain text, no diagram');
    const inner = el.querySelector('.huf-dsr-inner > div')!;
    const block = document.createElement('div');
    block.setAttribute('data-streamdown', 'mermaid-block');
    block.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="5" height="5"/></svg>';
    await act(async () => { inner.appendChild(block); await new Promise((r) => setTimeout(r, 20)); });
    const btn = block.querySelector<HTMLButtonElement>('.huf-dsr-expand-btn')!;
    expect(btn.getAttribute('aria-label')).toBe('Expand diagram');
    await act(async () => { btn.click(); });
    const dlg = document.body.querySelector('[role="dialog"]')!;
    expect(dlg.querySelector('svg')).toBeTruthy();
    expect(dlg.querySelector('[aria-label="Zoom in"]')).toBeTruthy();
  });

  it('update() re-renders and destroy() unmounts', async () => {
    const { el, handle } = await mount('first');
    await act(async () => { handle.update('second **x**'); });
    expect(el.textContent).toContain('second');
    await act(async () => { handle.destroy(); });
    expect(el.textContent).toBe('');
  });
});

describe('diagram theme', () => {
  afterEach(() => document.documentElement.removeAttribute('data-theme'));

  it('is dark under data-theme=dark and light under data-theme=light', () => {
    document.documentElement.setAttribute('data-theme', 'dark');
    expect(isDarkTheme()).toBe(true);
    document.documentElement.setAttribute('data-theme', 'light');
    expect(isDarkTheme()).toBe(false);
    expect(MERMAID_DARK.config.theme).toBe('dark');
    expect(MERMAID_LIGHT.config.theme).toBe('default');
  });

  it('falls back to prefers-color-scheme when no theme is stamped', () => {
    const original = window.matchMedia;
    window.matchMedia = ((q: string) => ({ matches: q.includes('dark'), addEventListener() {}, removeEventListener() {} })) as never;
    try { expect(isDarkTheme()).toBe(true); } finally { window.matchMedia = original; }
  });

  it('keeps one numbered list across a nested bullet group in the full renderer', async () => {
    const { el } = await mount('1. one\n   - a\n2. two\n3. three');
    expect(el.querySelectorAll('ol').length).toBe(1);
    expect(el.querySelectorAll('ol > li').length).toBe(3);
  });
});
