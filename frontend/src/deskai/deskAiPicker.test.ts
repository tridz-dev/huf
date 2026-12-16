// @vitest-environment jsdom
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

const dir = resolve(__dirname, '../../../huf/public/js/deskai');
const load = (f: string) => new Function(readFileSync(resolve(dir, f), 'utf8'))();

const FORM = `
<div id="huf-deskai-root"><button id="inside">x</button></div>
<div class="page-actions"><button class="btn btn-primary" id="save">Save</button></div>
<div class="form-section" data-fieldname="sec1"><div class="section-head">Details</div>
  <div class="section-body" data-fieldname="sec1">
    <div class="frappe-control" data-fieldname="customer"><input id="cust"></div>
    <div class="frappe-control" data-fieldname="api_pw"><input id="pw"></div>
    <div class="frappe-control" data-fieldname="items"><div class="grid-row" data-name="row1">
      <div class="grid-static-col" data-fieldname="qty"><span id="qtycell">3</span></div></div></div>
  </div></div>`;

let hook: any;
beforeEach(() => {
  document.body.innerHTML = FORM;
  const items = [{ name: 'row1', doctype: 'Item Row', qty: 3 }];
  (window as any).cur_frm = {
    doctype: 'Sales Order', docname: 'SO-1',
    doc: { customer: 'ACME', api_pw: 'hunter2', items },
    get_field: (fn: string) => ({ df: ({
      customer: { label: 'Customer', fieldtype: 'Link', fieldname: 'customer' },
      api_pw: { label: 'API Password', fieldtype: 'Password', fieldname: 'api_pw' },
    } as any)[fn] }),
  };
  (window as any).frappe = {
    get_route: () => ['Form', 'Sales Order', 'SO-1'],
    meta: { get_docfield: () => ({ label: 'Qty', fieldtype: 'Int', fieldname: 'qty' }) },
  };
  load('element_refs.js'); load('element_picker.js');
  hook = (window as any).hufDeskaiPicker;
  hook.clear(); hook.disarm();
});

const R = () => (window as any).hufDeskaiRefs;
const $ = (id: string) => document.getElementById(id)!;
const altClick = (el: Element) => el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, altKey: true }));

describe('element refs', () => {
  it('field', () => {
    expect(R().resolveRef($('cust'))).toEqual({ kind: 'field', doctype: 'Sales Order', docname: 'SO-1', fieldname: 'customer', label: 'Customer', fieldtype: 'Link', value: 'ACME', route: 'Form/Sales Order/SO-1' });
  });
  it('grid cell', () => {
    const r = R().resolveRef($('qtycell'));
    expect(r).toMatchObject({ kind: 'field', doctype: 'Item Row', fieldname: 'qty', value: 3, row: 'row1', label: 'Qty' });
  });
  it('section', () => {
    const r = R().resolveRef(document.querySelector('.section-head'));
    expect(r).toMatchObject({ kind: 'section', fieldname: 'sec1', label: 'Details' });
  });
  it('button', () => {
    const r = R().resolveRef($('save'));
    expect(r).toMatchObject({ kind: 'button', label: 'Save' });
    expect(R().refLabel(r)).toBe('Button: Save');
  });
  it('masks password', () => {
    expect(R().resolveRef($('pw')).value).toBe('***');
  });
  it('caps strings', () => {
    document.body.insertAdjacentHTML('beforeend', `<p id="long">${'a'.repeat(900)}</p>`);
    expect(R().resolveRef($('long')).text.length).toBeLessThanOrEqual(501);
  });
});

describe('picker', () => {
  it('alt-click captures, dedupes, ignores widget', () => {
    const cb = vi.fn(); hook.onChange(cb);
    altClick($('cust')); altClick($('cust')); altClick($('inside'));
    expect(hook.getRefs()).toHaveLength(1);
    expect(cb).toHaveBeenCalledTimes(1);
  });
  it('plain click does nothing when disarmed; armed captures; escape disarms', () => {
    $('cust').click();
    expect(hook.getRefs()).toHaveLength(0);
    hook.arm(); expect(hook.isActive()).toBe(true);
    $('cust').click();
    expect(hook.getRefs()).toHaveLength(1);
    expect(hook.handleEscape()).toBe(true);
    expect(hook.isActive()).toBe(false);
    expect(hook.handleEscape()).toBe(false);
  });
  it('caps at 5, removeAt, chips', () => {
    for (let i = 0; i < 7; i++) {
      document.body.insertAdjacentHTML('beforeend', `<p id="p${i}">text ${i}</p>`);
      altClick($('p' + i));
    }
    expect(hook.getRefs()).toHaveLength(5);
    const box = document.createElement('div'); hook.renderChips(box);
    expect(box.querySelectorAll('.huf-dk-chip')).toHaveLength(5);
    (box.querySelector('.huf-dk-chip-x') as HTMLElement).click();
    expect(hook.getRefs()).toHaveLength(4);
  });
});
