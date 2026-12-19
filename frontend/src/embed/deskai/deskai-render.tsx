/**
 * DeskAI message renderer. Renders an assistant answer (markdown) into any DOM element on a Desk
 * page by reusing the main chat's markdown stack (`MessageResponse`: GFM, tables, code, mermaid,
 * KaTeX, sanitised HTML, image policy). Adds an Expand viewer for wide/large blocks.
 *
 * Built by vite.deskai.config.ts to huf/public/embed/deskai-render.js; loaded lazily by
 * public/js/deskai/render_loader.js (window.hufDeskaiRender.render).
 */
import { createElement, useEffect, useRef, useState, type ComponentProps } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MessageResponse } from '@/components/ai-elements/message';
import { MermaidError } from '@/components/ai-elements/markdown/MermaidError';
import { isAllowedImageSrc } from '@/components/ai-elements/markdown/markdownImages';
import { openExpand, closeExpand, type ExpandKind } from './expand';
import css from './deskai-render.css?inline';

export interface RenderOptions {
  /** Called when a message finishes (re)rendering. */
  onRendered?: () => void;
  /** Largest code block (lines) shown without an Expand button. Default 12. */
  codeExpandLines?: number;
}

const STYLE_ID = 'huf-dsr-style';
export function ensureStyles(doc: Document = document): void {
  if (doc.getElementById(STYLE_ID)) return;
  const s = doc.createElement('style');
  s.id = STYLE_ID;
  s.textContent = css;
  doc.head.appendChild(s);
}

const VIDEO_EXT = /\.(mp4|webm|ogv|mov)(\?|#|$)/i;

function MdLink(props: ComponentProps<'a'> & { node?: unknown }) {
  const { node: _n, children, href, ...rest } = props;
  if (href && VIDEO_EXT.test(href) && isAllowedImageSrc(href, window.location.origin)) {
    return (
      <video className="huf-dsr-media" controls preload="metadata" src={href} aria-label={typeof children === 'string' ? children : 'Video'} />
    );
  }
  const blocked = (rest as Record<string, unknown>)['data-blocked-image'] === 'true';
  if (blocked) {
    const alt = String((rest as Record<string, unknown>)['data-alt'] ?? '');
    const loadable = typeof href === 'string' && /^https?:\/\//i.test(href);
    return (
      <a
        href={loadable ? href : undefined}
        role="button"
        className="huf-dsr-blocked-image"
        data-testid="blocked-markdown-image"
        onClick={(e) => {
          e.preventDefault();
          if (!loadable) return;
          const img = document.createElement('img');
          img.src = href as string;
          img.alt = alt;
          img.loading = 'lazy';
          img.referrerPolicy = 'no-referrer';
          (e.currentTarget as HTMLElement).replaceWith(img);
        }}
      >
        {alt ? `External image: ${alt}` : 'External image'} (click to load)
      </a>
    );
  }
  const { ['data-blocked-image']: _b, ['data-alt']: _a, ...clean } = rest as Record<string, unknown>;
  return (
    <a {...(clean as ComponentProps<'a'>)} href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

const COMPONENTS = { a: MdLink } as unknown as ComponentProps<typeof MessageResponse>['components'];

/* ---------- Expand decoration (DOM, idempotent, observer-driven) ---------- */

interface Target { el: HTMLElement; kind: ExpandKind; source: Element; label: string }

function findTargets(host: HTMLElement, codeLines: number): Target[] {
  const out: Target[] = [];
  host.querySelectorAll<HTMLElement>('div[data-streamdown="table-wrapper"]').forEach((el) => {
    out.push({ el, kind: 'table', source: el.querySelector('table') ?? el, label: 'table' });
  });
  host.querySelectorAll<HTMLElement>('[data-streamdown="mermaid-block"]').forEach((el) => {
    // The block also holds toolbar icons (download, copy): the diagram is the svg outside any button.
    const svg = Array.from(el.querySelectorAll('svg')).find((node) => !node.closest('button'));
    if (svg) out.push({ el, kind: 'diagram', source: svg, label: 'diagram' });
  });
  host.querySelectorAll<HTMLImageElement>('img').forEach((img) => {
    if (img.closest('.huf-dsr-expand-btn')) return;
    out.push({ el: (img.closest('[data-streamdown="image-wrapper"]') as HTMLElement) ?? img.parentElement!, kind: 'image', source: img, label: 'image' });
  });
  host.querySelectorAll<HTMLElement>('pre').forEach((pre) => {
    // Streamdown renders one block <span> per line (no "\n" in the text), plain <pre> uses newlines.
    const lines = Math.max((pre.textContent ?? '').split('\n').length, pre.querySelectorAll('code > span').length);
    if (lines <= codeLines) return;
    if (pre.closest('[data-streamdown="mermaid-block"]')) return;
    const box = (pre.closest('[data-streamdown="code-block"]') as HTMLElement) ?? pre;
    out.push({ el: box, kind: 'code', source: pre, label: 'code' });
  });
  return out;
}

function decorate(host: HTMLElement, codeLines: number): void {
  for (const t of findTargets(host, codeLines)) {
    if (!t.el || t.el.querySelector(':scope > .huf-dsr-expand-btn')) continue;
    if (t.el === host) continue;
    t.el.classList.add('huf-dsr-block', 'has-expand');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'huf-dsr-expand-btn';
    btn.textContent = '⤢';
    btn.title = `Expand ${t.label}`;
    btn.setAttribute('aria-label', `Expand ${t.label}`);
    btn.setAttribute('aria-haspopup', 'dialog');
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      openExpand({ kind: t.kind, source: t.source, returnFocus: btn, title: t.label[0].toUpperCase() + t.label.slice(1) });
    });
    t.el.appendChild(btn);
    if (t.kind === 'code') addCopy(t.el, t.source);
  }
}

/** Copy button for bare <pre> blocks (Streamdown's own code blocks ship one). */
function addCopy(box: HTMLElement, pre: Element): void {
  if (box.querySelector('[data-streamdown="code-block-copy-button"], .huf-dsr-code-copy')) return;
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'huf-dsr-code-copy';
  b.textContent = 'Copy';
  b.setAttribute('aria-label', 'Copy code');
  b.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(pre.textContent ?? ''); b.textContent = 'Copied'; }
    catch { b.textContent = 'Failed'; }
    setTimeout(() => { b.textContent = 'Copy'; }, 1500);
  });
  box.appendChild(b);
}

/** Desk dark mode: an explicit data-theme wins, otherwise the OS preference. */
export function isDarkTheme(doc: Document = document): boolean {
  const explicit = doc.documentElement.getAttribute('data-theme');
  if (explicit === 'dark') return true;
  if (explicit === 'light') return false;
  return !!doc.defaultView?.matchMedia?.('(prefers-color-scheme: dark)').matches;
}

export const MERMAID_LIGHT = { errorComponent: MermaidError, config: { theme: 'default' } } as const;
export const MERMAID_DARK = { errorComponent: MermaidError, config: { theme: 'dark' } } as const;

/** Tracks the Desk theme so diagrams re-render when it is switched. */
function useDark(): boolean {
  const [dark, setDark] = useState(() => isDarkTheme());
  useEffect(() => {
    const update = () => setDark(isDarkTheme());
    const mo = new MutationObserver(update);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    const mq = window.matchMedia?.('(prefers-color-scheme: dark)');
    mq?.addEventListener?.('change', update);
    return () => { mo.disconnect(); mq?.removeEventListener?.('change', update); };
  }, []);
  return dark;
}

function Message({ markdown, opts }: { markdown: string; opts: RenderOptions }) {
  const ref = useRef<HTMLDivElement>(null);
  const lines = opts.codeExpandLines ?? 12;
  const dark = useDark();
  useEffect(() => {
    const host = ref.current;
    if (!host) return;
    decorate(host, lines);
    opts.onRendered?.();
    // Mermaid and highlighted code arrive asynchronously; keep decorating until the DOM settles.
    const mo = new MutationObserver(() => decorate(host, lines));
    mo.observe(host, { childList: true, subtree: true });
    return () => mo.disconnect();
  }, [markdown, lines, opts]);
  return (
    <div ref={ref} className="huf-dsr-inner">
      <MessageResponse key={dark ? 'dark' : 'light'} components={COMPONENTS} mermaid={(dark ? MERMAID_DARK : MERMAID_LIGHT) as never}>{markdown}</MessageResponse>
    </div>
  );
}

/* ---------- Public API ---------- */

const roots = new WeakMap<Element, Root>();

export interface RenderHandle { update(markdown: string): void; destroy(): void }

export function renderMessage(el: HTMLElement, markdown: string, opts: RenderOptions = {}): RenderHandle {
  ensureStyles(el.ownerDocument);
  el.classList.add('huf-dsr');
  let root = roots.get(el);
  if (!root) {
    root = createRoot(el);
    roots.set(el, root);
  }
  const draw = (md: string) => root!.render(createElement(Message, { markdown: String(md ?? ''), opts }));
  draw(markdown);
  return {
    update: draw,
    destroy() { root!.unmount(); roots.delete(el); el.classList.remove('huf-dsr'); },
  };
}

/** Alias kept for hosts that think in "render into a container". */
export const renderInto = renderMessage;
export { openExpand, closeExpand };
export const version = '1';
