// @vitest-environment jsdom
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { beforeEach, describe, expect, it } from 'vitest';

const src = readFileSync(path.resolve(__dirname, '../../../../../huf/public/js/deskai/render_loader.js'), 'utf8');

type Loader = {
  _setImporter(fn: (u: string) => Promise<unknown>): void; render(el: HTMLElement, md: string): Promise<boolean>; fallback(el: HTMLElement, md: string): HTMLElement };
let api: Loader;

beforeEach(() => {
  document.body.innerHTML = '';
  delete (window as { hufDeskaiRender?: unknown }).hufDeskaiRender;
  new Function(src).call(window);
  api = (window as unknown as { hufDeskaiRender: Loader }).hufDeskaiRender;
});

function fb(md: string) {
  const el = document.createElement('div');
  document.body.appendChild(el);
  api.fallback(el, md);
  return el;
}

describe('render_loader fallback renderer', () => {
  it('renders paragraphs, bold, italic, inline code', () => {
    const el = fb('Hi **bold** and *it* and `code`\nsecond line');
    expect(el.querySelector('p strong')?.textContent).toBe('bold');
    expect(el.querySelector('p em')?.textContent).toBe('it');
    expect(el.querySelector('p code')?.textContent).toBe('code');
    expect(el.querySelector('br')).toBeTruthy();
    expect(el.textContent).not.toContain('**');
  });

  it('renders lists, headings and fences', () => {
    const el = fb('# T\n\n- a\n- b\n\n1. x\n2. y\n\n```py\nprint(1)\n```');
    expect(el.querySelector('h1')?.textContent).toBe('T');
    expect(el.querySelectorAll('ul li').length).toBe(2);
    expect(el.querySelectorAll('ol li').length).toBe(2);
    expect(el.querySelector('pre code')?.textContent).toBe('print(1)');
  });

  it('renders simple tables', () => {
    const el = fb('| a | b |\n|---|---|\n| 1 | **2** |');
    expect(el.querySelectorAll('th').length).toBe(2);
    expect(el.querySelector('td strong')?.textContent).toBe('2');
  });

  it('links get rel=noopener and unsafe schemes are not linked', () => {
    const el = fb('[ok](https://e.com) [bad](javascript:alert(1))');
    const a = el.querySelectorAll('a');
    expect(a.length).toBe(1);
    expect(a[0].rel).toContain('noopener');
    expect(a[0].target).toBe('_blank');
  });

  it('never interprets untrusted HTML', () => {
    const el = fb('<img src=x onerror="window.__pwn=1"> <script>window.__pwn=2</script>\n\n```\n<b>raw</b>\n```');
    expect(el.querySelector('img')).toBeNull();
    expect(el.querySelector('script')).toBeNull();
    expect(el.querySelector('b')).toBeNull();
    expect(el.textContent).toContain('<script>');
    expect((window as unknown as { __pwn?: number }).__pwn).toBeUndefined();
  });

  it('render() draws the fallback immediately and keeps it when the bundle fails to load', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    api._setImporter(() => Promise.reject(new Error('404')));
    const ok = await api.render(el, '**hi**');
    expect(ok).toBe(false);
    expect(el.querySelector('strong')?.textContent).toBe('hi');
  });
});

describe('render_loader upgrade', () => {
  it('lazy-loads the bundle once and hands the element to renderMessage', async () => {
    let loads = 0;
    const calls: string[] = [];
    api._setImporter(async () => {
      loads++;
      return { renderMessage: (el: HTMLElement, md: string) => { calls.push(md); el.textContent = 'full:' + md; return { update: (m: string) => calls.push('u:' + m), destroy() {} }; } };
    });
    const a = document.createElement('div');
    const b = document.createElement('div');
    document.body.append(a, b);
    expect(await api.render(a, 'one')).toBe(true);
    expect(await api.render(b, 'two')).toBe(true);
    expect(loads).toBe(1);
    expect(a.textContent).toBe('full:one');
    await api.render(a, 'one more');
    expect(calls).toContain('u:one more');
  });
});

describe('render_loader numbered lists', () => {
  it('keeps one numbered list across a nested bullet group', () => {
    const el = fb('1. one\n   - a\n   - b\n2. two\n3. three');
    expect(el.querySelectorAll('ol').length).toBe(1);
    expect(el.querySelectorAll('ol > li').length).toBe(3);
    expect(el.querySelectorAll('ol > li:first-child > ul > li').length).toBe(2);
  });

  it('honours the first number of a list', () => {
    const el = fb('3. three\n4. four');
    expect(el.querySelector('ol')?.getAttribute('start')).toBe('3');
  });
});
