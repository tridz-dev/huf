/**
 * Full-screen "Expand" viewer for DeskAI messages. Plain DOM (no React) so it works on any
 * Desk page. One dialog at a time, mounted on document.body.
 */

export type ExpandKind = 'table' | 'image' | 'diagram' | 'code';

export interface ExpandOptions {
  kind: ExpandKind;
  /** Node to show; it is cloned, the original stays in the message. */
  source: Element;
  title?: string;
  /** Element to refocus on close. Defaults to document.activeElement. */
  returnFocus?: HTMLElement | null;
}

const FOCUSABLE =
  'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

let current: { close: () => void } | null = null;
let seq = 0;

const KIND_LABEL: Record<ExpandKind, string> = {
  table: 'Table',
  image: 'Image',
  diagram: 'Diagram',
  code: 'Code',
};

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  cls: string,
  attrs: Record<string, string> = {},
  text?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  node.className = cls;
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}

export function closeExpand(): void {
  current?.close();
}

export function isExpandOpen(): boolean {
  return current !== null;
}

export function openExpand(opts: ExpandOptions): () => void {
  closeExpand();
  const restore = opts.returnFocus ?? (document.activeElement as HTMLElement | null);
  const id = `huf-dsr-dlg-${++seq}`;
  const title = opts.title || KIND_LABEL[opts.kind];

  const overlay = el('div', 'huf-dsr-overlay');
  const dialog = el('div', `huf-dsr-dialog huf-dsr-dialog--${opts.kind}`, {
    role: 'dialog',
    'aria-modal': 'true',
    'aria-labelledby': `${id}-title`,
    tabindex: '-1',
  });
  const header = el('div', 'huf-dsr-dialog-head');
  header.appendChild(el('h2', 'huf-dsr-dialog-title', { id: `${id}-title` }, title));
  const tools = el('div', 'huf-dsr-dialog-tools');
  header.appendChild(tools);
  const closeBtn = el('button', 'huf-dsr-btn', { type: 'button', 'aria-label': 'Close' }, '✕');
  header.appendChild(closeBtn);
  const body = el('div', 'huf-dsr-dialog-body');
  dialog.append(header, body);
  overlay.appendChild(dialog);

  const clone = opts.source.cloneNode(true) as Element;
  clone.querySelectorAll('.huf-dsr-expand-btn').forEach((n) => n.remove());
  // A diagram's styles are scoped to its id, so the clone keeps it (CSS matches both copies).
  if (opts.kind !== 'diagram') clone.removeAttribute('id');

  const zoomable = opts.kind === 'image' || opts.kind === 'diagram';
  if (zoomable) {
    body.classList.add('huf-dsr-zoom-body');
    const stage = el('div', 'huf-dsr-stage');
    stage.appendChild(clone);
    body.appendChild(stage);
    let scale = 1;
    const apply = () => {
      stage.style.setProperty("zoom", String(scale));
      stage.dataset.scale = String(scale);
    };
    const set = (s: number) => {
      scale = Math.min(8, Math.max(0.25, s));
      stage.classList.toggle('is-zoomed', scale !== 1);
      apply();
    };
    const mk = (label: string, text: string, fn: () => void) => {
      const b = el('button', 'huf-dsr-btn', { type: 'button', 'aria-label': label, title: label }, text);
      b.addEventListener('click', fn);
      tools.appendChild(b);
      return b;
    };
    mk('Zoom out', '−', () => set(scale / 1.25));
    mk('Zoom in', '+', () => set(scale * 1.25));
    mk('Fit to screen', 'Fit', () => set(1));
    body.addEventListener('wheel', (e) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      set(scale * (e.deltaY < 0 ? 1.1 : 1 / 1.1));
    }, { passive: false });
    set(1);
  } else {
    body.appendChild(clone);
    if (opts.kind === 'table' || opts.kind === 'code') body.setAttribute('tabindex', '0');
  }

  const prevOverflow = document.body.style.overflow;
  document.body.style.overflow = 'hidden';
  document.body.appendChild(overlay);

  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
      return;
    }
    if (e.key !== 'Tab') return;
    const items = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE));
    if (!items.length) {
      e.preventDefault();
      dialog.focus();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === dialog)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    } else if (!dialog.contains(active)) {
      e.preventDefault();
      first.focus();
    }
  };
  document.addEventListener('keydown', onKey, true);
  overlay.addEventListener('mousedown', (e) => {
    if (e.target === overlay) close();
  });
  closeBtn.addEventListener('click', () => close());

  function close() {
    if (current?.close !== close) return;
    current = null;
    document.removeEventListener('keydown', onKey, true);
    overlay.remove();
    document.body.style.overflow = prevOverflow;
    if (restore && restore.isConnected) restore.focus();
  }
  current = { close };
  closeBtn.focus();
  return close;
}
