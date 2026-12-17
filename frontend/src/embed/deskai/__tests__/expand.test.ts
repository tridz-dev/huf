// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { closeExpand, isExpandOpen, openExpand } from '../expand';

afterEach(() => {
  closeExpand();
  document.body.innerHTML = '';
});

function setup() {
  document.body.innerHTML = `<button id="opener">open</button><table id="t"><tr><td>1</td></tr></table>`;
  const opener = document.getElementById('opener') as HTMLButtonElement;
  opener.focus();
  return { opener, table: document.getElementById('t')! };
}

describe('expand viewer', () => {
  it('opens an accessible modal on document.body with a cloned source', () => {
    const { opener, table } = setup();
    openExpand({ kind: 'table', source: table, returnFocus: opener, title: 'Table' });
    const dlg = document.body.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(dlg).toBeTruthy();
    expect(dlg.getAttribute('aria-modal')).toBe('true');
    const labelId = dlg.getAttribute('aria-labelledby')!;
    expect(document.getElementById(labelId)?.textContent).toBe('Table');
    expect(dlg.querySelector('table')).toBeTruthy();
    expect(dlg.querySelector('#t')).toBeNull(); // id stripped from the clone
    expect(document.body.lastElementChild?.classList.contains('huf-dsr-overlay')).toBe(true);
    expect(dlg.contains(document.activeElement)).toBe(true);
  });

  it('closes on Escape and restores focus', () => {
    const { opener, table } = setup();
    openExpand({ kind: 'table', source: table, returnFocus: opener });
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(isExpandOpen()).toBe(false);
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it('closes on the close button and on a click outside, not inside', () => {
    const { opener, table } = setup();
    openExpand({ kind: 'table', source: table, returnFocus: opener });
    document.querySelector('.huf-dsr-dialog')!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    expect(isExpandOpen()).toBe(true);
    document.querySelector('.huf-dsr-overlay')!.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }));
    expect(isExpandOpen()).toBe(false);
    openExpand({ kind: 'table', source: table, returnFocus: opener });
    (document.querySelector('[aria-label="Close"]') as HTMLElement).click();
    expect(isExpandOpen()).toBe(false);
    expect(document.activeElement).toBe(opener);
  });

  it('traps Tab focus inside the dialog', () => {
    const { table } = setup();
    openExpand({ kind: 'image', source: table });
    const btns = Array.from(document.querySelectorAll<HTMLElement>('.huf-dsr-dialog button'));
    const last = btns[btns.length - 1];
    last.focus();
    const ev = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
    document.dispatchEvent(ev);
    expect(ev.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(btns[0]);
    const back = new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true });
    document.dispatchEvent(back);
    expect(document.activeElement).toBe(last);
  });

  it('zoom controls scale images and diagrams; Fit resets', () => {
    const { table } = setup();
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    document.body.appendChild(svg);
    openExpand({ kind: 'diagram', source: svg });
    const stage = document.querySelector<HTMLElement>('.huf-dsr-stage')!;
    (document.querySelector('[aria-label="Zoom in"]') as HTMLElement).click();
    expect(Number(stage.dataset.scale)).toBeGreaterThan(1);
    (document.querySelector('[aria-label="Fit to screen"]') as HTMLElement).click();
    expect(stage.dataset.scale).toBe('1');
    expect(table).toBeTruthy();
  });

  it('only one dialog exists at a time and body scroll is restored', () => {
    const { table } = setup();
    document.body.style.overflow = 'auto';
    openExpand({ kind: 'table', source: table });
    openExpand({ kind: 'table', source: table });
    expect(document.querySelectorAll('[role="dialog"]').length).toBe(1);
    closeExpand();
    expect(document.body.style.overflow).toBe('auto');
  });
});
