// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const sources = import.meta.glob('../../../huf/public/js/deskai/dialog_watcher.js', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;
const script = Object.values(sources)[0];

function modal(html: string, parent: ParentNode = document.body, show = true) {
  const el = document.createElement('div');
  el.className = 'modal fade' + (show ? ' show' : '');
  el.innerHTML = `<div class="modal-dialog"><div class="modal-content">${html}</div></div>`;
  parent.appendChild(el);
  return el;
}

const form = `
  <div class="modal-header"><h4 class="modal-title">Send Email</h4></div>
  <div class="modal-body">
    <div class="frappe-control" data-fieldname="to" data-fieldtype="Data"><label class="control-label">To</label><input value="a@b.co"></div>
    <div class="frappe-control" data-fieldname="pw" data-fieldtype="Password"><label class="control-label">Secret</label><input type="password" value="hunter2"></div>
  </div>
  <div class="modal-footer"><button>Cancel</button><button class="btn-primary">Send</button></div>`;

const observers: MutationObserver[] = [];
const RealMO = window.MutationObserver;

beforeEach(() => {
  vi.useFakeTimers();
  window.MutationObserver = class extends RealMO {
    constructor(cb: MutationCallback) { super(cb); observers.push(this); }
  } as typeof MutationObserver;
  document.body.innerHTML = '';
  delete (window as any).hufDeskaiDialogs;
  new Function(script)();
});
afterEach(() => {
  observers.splice(0).forEach((o) => o.disconnect());
  window.MutationObserver = RealMO;
  vi.useRealTimers();
});

describe('hufDeskaiDialogs', () => {
  it('reads title, fields and buttons, masking passwords', () => {
    modal(form);
    const d = (window as any).hufDeskaiDialogs.getOpenDialogs();
    expect(d).toHaveLength(1);
    expect(d[0].title).toBe('Send Email');
    expect(d[0].buttons).toEqual(['Cancel', 'Send']);
    expect(d[0].fields[0]).toMatchObject({ fieldname: 'to', label: 'To', fieldtype: 'Data', value: 'a@b.co' });
    expect(d[0].fields[1].value).not.toContain('hunter2');
    expect(d[0].fields[1].value).not.toBe('');
  });

  it('ignores modals inside the DeskAI root', () => {
    const root = document.createElement('div');
    root.id = 'huf-deskai-root';
    document.body.appendChild(root);
    modal(form, root);
    expect((window as any).hufDeskaiDialogs.getOpenDialogs()).toEqual([]);
    expect((window as any).hufDeskaiDialogs.summary()).toBe('');
  });

  it('captures newly opened dialogs once and drains them', async () => {
    const api = (window as any).hufDeskaiDialogs;
    api.start();
    modal(form);
    await vi.advanceTimersByTimeAsync(400);
    const first = api.drainUnreported();
    expect(first).toHaveLength(1);
    expect(first[0].title).toBe('Send Email');
    await vi.advanceTimersByTimeAsync(2500);
    expect(api.drainUnreported()).toEqual([]);
  });

  it('does not watch until started and stops cleanly', async () => {
    const api = (window as any).hufDeskaiDialogs;
    modal(form);
    await vi.advanceTimersByTimeAsync(400);
    expect(api.drainUnreported()).toEqual([]);
    api.start();
    await vi.advanceTimersByTimeAsync(400);
    expect(api.drainUnreported()).toHaveLength(1);
    api.stop();
    modal(form);
    await vi.advanceTimersByTimeAsync(400);
    expect(api.drainUnreported()).toEqual([]);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('masks values by field name or label pattern, not just Password', () => {
    const api = (window as any).hufDeskaiDialogs;
    const ctl = (name: string, label: string, value: string) =>
      `<div class="frappe-control" data-fieldname="${name}" data-fieldtype="Data"><label class="control-label">${label}</label><input value="${value}"></div>`;
    modal(`<h4 class="modal-title">Keys</h4>${ctl('api_key', 'Key', 'k1')}${ctl('x', 'Client Secret', 'k2')}${ctl('access_key_id', 'Id', 'k3')}${ctl('city', 'City', 'Paris')}`);
    const f = api.getOpenDialogs()[0].fields;
    expect(f.map((x: any) => x.value)).toEqual(['••••••', '••••••', '••••••', 'Paris']);
  });

  it('never closes dialogs and drops closed ones', async () => {
    const api = (window as any).hufDeskaiDialogs;
    api.start();
    const el = modal(form);
    api.setRunActive(true);
    await vi.advanceTimersByTimeAsync(10000);
    expect(el.classList.contains('show')).toBe(true);
    el.classList.remove('show');
    expect(api.getOpenDialogs()).toEqual([]);
  });

  it('summary is short and masks secrets', () => {
    const api = (window as any).hufDeskaiDialogs;
    modal(form);
    const s = api.summary();
    expect(s).toContain('Send Email');
    expect(s).toContain('Send');
    expect(s).not.toContain('hunter2');
    const big = Array.from({ length: 80 }, (_, i) =>
      `<div class="frappe-control" data-fieldname="f${i}" data-fieldtype="Data"><label class="control-label">Field ${i}</label><input value="${'x'.repeat(100)}"></div>`).join('');
    modal(`<h4 class="modal-title">Big</h4>${big}`);
    expect(api.summary().length).toBeLessThanOrEqual(1500);
  });
});
