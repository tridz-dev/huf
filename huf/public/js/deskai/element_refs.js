/* Huf DeskAI element refs: DOM element -> flat semantic Frappe reference.
 * Ref keys: kind, doctype, docname, fieldname, label, fieldtype, value, tag, text, row, route.
 * Plain script, exposes window.hufDeskaiRefs = { resolveRef, refLabel }. */
(function () {
  'use strict';
  var CAP = 500;
  var SECRET = /^(Password)$/;
  var SECRET_NAME = /(password|passwd|secret|api_key|token|private_key)/i;

  function str(v, max) {
    if (v === null || v === undefined) return '';
    if (typeof v === 'object') { try { v = JSON.stringify(v); } catch (e) { v = String(v); } }
    v = String(v).replace(/\s+/g, ' ').trim();
    var m = max || CAP;
    return v.length > m ? v.slice(0, m) + '…' : v;
  }
  function txt(el) { return el ? str(el.innerText || el.textContent || '') : ''; }
  function route() {
    try {
      var r = typeof frappe !== 'undefined' && frappe.get_route ? frappe.get_route() : null;
      if (r && r.length) return str(r.join('/'));
    } catch (e) { /* ignore */ }
    return '';
  }
  function g(name) { try { return window[name]; } catch (e) { return undefined; } }
  function isSecret(df) {
    if (!df) return false;
    return SECRET.test(df.fieldtype || '') || SECRET_NAME.test(df.fieldname || '') && (df.fieldtype === 'Data' || df.fieldtype === 'Small Text') && df.options === 'Password';
  }
  function getDf(frm, doctype, fieldname, docname) {
    try { var f = frm && frm.get_field ? frm.get_field(fieldname) : null; if (f && f.df) return f.df; } catch (e) { /* ignore */ }
    try {
      if (typeof frappe !== 'undefined' && frappe.meta && frappe.meta.get_docfield) return frappe.meta.get_docfield(doctype, fieldname, docname);
    } catch (e2) { /* ignore */ }
    return null;
  }
  function findRow(frm, name) {
    if (!frm || !frm.doc) return null;
    for (var k in frm.doc) {
      var v = frm.doc[k];
      if (Array.isArray(v)) for (var i = 0; i < v.length; i++) if (v[i] && v[i].name === name) return v[i];
    }
    return null;
  }
  function compact(o) {
    var out = {};
    ['kind', 'doctype', 'docname', 'fieldname', 'label', 'fieldtype', 'value', 'tag', 'text', 'row', 'route'].forEach(function (k) {
      var v = o[k];
      if (v === null || v === undefined || v === '') return;
      out[k] = typeof v === 'string' ? str(v) : v;
    });
    return out;
  }
  function currentDoctype() {
    var frm = g('cur_frm'), lst = g('cur_list');
    if (frm && frm.doctype) return frm.doctype;
    if (lst && lst.doctype) return lst.doctype;
    var r = route().split('/');
    return (r[0] === 'Form' || r[0] === 'List') && r[1] ? r[1] : '';
  }

  function field(el, base) {
    var frm = g('cur_frm');
    if (!frm) return null;
    var ctrl = el.closest('.frappe-control[data-fieldname]');
    if (!ctrl) return null;
    var fieldname = ctrl.getAttribute('data-fieldname');
    var doctype = frm.doctype, docname = frm.docname, rowName = '', doc = frm.doc;
    var gridRow = el.closest('.grid-row[data-name]');
    if (gridRow) {
      rowName = gridRow.getAttribute('data-name');
      var col = el.closest('[data-fieldname]');
      var cf = col && col.getAttribute('data-fieldname');
      var child = findRow(frm, rowName);
      if (cf && child) { fieldname = cf; doctype = child.doctype || doctype; docname = child.name; doc = child; }
      else if (cf) fieldname = cf;
    }
    var df = getDf(frm, doctype, fieldname, docname);
    var value = doc ? doc[fieldname] : undefined;
    if (value && (isSecret(df) || SECRET_NAME.test(fieldname) && !df)) value = '***';
    base.kind = 'field'; base.doctype = doctype; base.docname = docname; base.fieldname = fieldname;
    base.label = df ? df.label : ''; base.fieldtype = df ? df.fieldtype : '';
    base.value = typeof value === 'object' && value !== null ? str(value) : value;
    if (rowName) base.row = rowName;
    return base;
  }
  function listRow(el, base) {
    var row = el.closest('.list-row[data-name], .list-row-container [data-name]');
    if (!row) return null;
    base.kind = 'list_row'; base.docname = row.getAttribute('data-name'); base.text = txt(row);
    return base;
  }
  function reportCell(el, base) {
    var cell = el.closest('.dt-cell');
    if (!cell) return null;
    var rowEl = cell.closest('.dt-row');
    base.kind = 'report_cell'; base.value = txt(cell);
    var col = cell.getAttribute('data-col-index');
    if (col !== null) base.fieldname = col;
    if (rowEl) {
      var cells = rowEl.querySelectorAll('.dt-cell'), vals = [];
      for (var i = 0; i < cells.length && i < 12; i++) vals.push(str(txt(cells[i]), 40));
      base.text = vals.join(' | ');
      var ri = cell.getAttribute('data-row-index');
      if (ri !== null) base.row = ri;
    }
    return base;
  }
  function tab(el, base) {
    var link = el.closest('.form-tabs-list li, .nav-link[data-fieldname]');
    var pane = el.closest('.tab-pane[data-fieldname]');
    if (!link && !pane) return null;
    var node = link || pane;
    var fn = node.getAttribute('data-fieldname') || (link && link.querySelector('[data-fieldname]') && link.querySelector('[data-fieldname]').getAttribute('data-fieldname')) || '';
    base.kind = 'tab'; base.fieldname = fn;
    base.label = link ? txt(link.querySelector('.form-tab-label, a') || link) : fn;
    return base;
  }
  function section(el, base) {
    var s = el.closest('.form-section[data-fieldname], .section-body[data-fieldname]');
    if (!s) return null;
    var head = s.querySelector('.section-head') || (s.closest('.form-section') || s).querySelector('.section-head');
    base.kind = 'section'; base.fieldname = s.getAttribute('data-fieldname');
    base.label = head ? txt(head) : base.fieldname;
    return base;
  }
  function button(el, base) {
    var b = el.closest('.btn, button');
    if (!b || !b.closest('.page-actions, .form-toolbar, .menu-btn-group, .btn-group-menu, .custom-btn-group, .standard-actions, .form-page-actions')) return null;
    base.kind = 'button';
    base.label = str(txt(b) || b.getAttribute('aria-label') || b.title || '', 80);
    return base;
  }
  function globalSearch(el, base) {
    var box = el.closest('#navbar-search, .search-bar, .navbar-search-box, #navbar-search-area');
    if (!box) return null;
    var input = box.querySelector('input');
    base.kind = 'global_search'; base.value = input ? input.value : '';
    base.label = input ? input.getAttribute('placeholder') : '';
    return base;
  }
  function comment(el, base) {
    var box = el.closest('.form-timeline, .comment-box, .timeline-item, .comment-input-wrapper, .new-comment');
    if (!box) return null;
    var a = box.querySelector('.comment-author, .timeline-item-title strong');
    var c = box.querySelector('.comment-content, .timeline-item-body, .comment-text');
    base.kind = 'comment'; base.label = a ? txt(a) : '';
    base.text = c ? txt(c) : '';
    base.docname = box.getAttribute('data-comment-id') || box.getAttribute('data-name') || base.docname;
    return base;
  }
  function generic(el, base) {
    base.kind = 'element';
    base.tag = el.tagName ? el.tagName.toLowerCase() : '';
    base.text = txt(el);
    return base;
  }

  function resolveRef(el) {
    if (!el || !el.closest) return null;
    var base = { route: route(), doctype: currentDoctype() };
    var fns = [field, listRow, reportCell, tab, section, button, globalSearch, comment, generic];
    for (var i = 0; i < fns.length; i++) {
      var r = fns[i](el, base);
      if (r) return compact(r);
    }
    return null;
  }

  function refLabel(ref) {
    if (!ref) return '?';
    var t = function (v, n) { return str(v, n || 24); };
    switch (ref.kind) {
      case 'field': {
        var s = (ref.doctype || '?') + ' › ' + (ref.label || ref.fieldname || '?');
        if (ref.value !== undefined && typeof ref.value !== 'object' && String(ref.value) !== '') s += ' = ' + t(ref.value, 20);
        return s;
      }
      case 'list_row': return 'List: ' + (ref.doctype || '?') + (ref.docname ? ' ' + ref.docname : ' row');
      case 'report_cell': return 'Report cell' + (ref.value ? ': ' + t(ref.value) : '');
      case 'tab': return 'Tab: ' + (ref.label || ref.fieldname || '?');
      case 'section': return 'Section: ' + (ref.label || ref.fieldname || '?');
      case 'button': return 'Button: ' + (ref.label || '?');
      case 'global_search': return 'Global search' + (ref.value ? ': ' + t(ref.value) : '');
      case 'comment': return 'Comment' + (ref.label ? ' by ' + t(ref.label) : '');
      default: return 'Element <' + (ref.tag || '?') + '>' + (ref.text ? ' ' + t(ref.text, 20) : '');
    }
  }

  window.hufDeskaiRefs = { resolveRef: resolveRef, refLabel: refLabel };
})();
