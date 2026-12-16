/**
 * Huf DeskAI dialog watcher (read-only).
 * Observes Bootstrap/Frappe modals and reports title, fields and buttons so
 * the agent knows what dialog the user is looking at. Never closes or clicks
 * anything. Modals inside #huf-deskai-root are ignored.
 *
 * window.hufDeskaiDialogs = {start, getOpenDialogs, drainUnreported,
 *                            setRunActive, summary}
 */
(function () {
  'use strict';
  if (window.hufDeskaiDialogs) return;

  var ROOT_SELECTOR = '#huf-deskai-root';
  var CAPTURE_DELAY_MS = 150;
  var SUMMARY_MAX = 1500;
  var VALUE_MAX = 200;
  var MASK = '••••••';
  // Keep in sync with SECRET_NAME in element_refs.js and SECRET_FIELDNAME in element_context.py.
  var SECRET_NAME = /(password|passwd|secret|token|api_key|apikey|private_key|access_key|auth)/i;

  var started = false;
  var runActive = false;
  var tracked = [];     // modal elements currently known to be open
  var unreported = [];  // snapshots captured but not yet drained
  var timers = [];
  var observer = null;

  function clip(text, max) {
    var t = String(text == null ? '' : text).replace(/\s+/g, ' ').trim();
    return t.length > max ? t.slice(0, max) + '…' : t;
  }

  function isOwn(el) {
    return !!(el.closest && el.closest(ROOT_SELECTOR));
  }

  function isOpen(el) {
    return document.contains(el) && el.classList.contains('show') && !isOwn(el) &&
      !!el.querySelector('.modal-dialog, .modal-content');
  }

  function readValue(ctl, input, fieldtype, name, label) {
    var value = '';
    if (input) {
      if (input.type === 'checkbox' || input.type === 'radio') {
        value = input.checked ? 1 : 0;
      } else {
        value = input.value;
      }
    } else {
      var st = ctl.querySelector('.control-value, .like-disabled-input');
      value = st ? st.textContent : '';
    }
    if (fieldtype === 'Password' || (input && input.type === 'password') ||
        SECRET_NAME.test(name || '') || SECRET_NAME.test(label || '')) {
      return value ? MASK : '';
    }
    return typeof value === 'string' ? clip(value, VALUE_MAX) : value;
  }

  function readFields(modal) {
    var out = [];
    var seen = {};
    var ctls = modal.querySelectorAll('.frappe-control[data-fieldname]');
    for (var i = 0; i < ctls.length; i++) {
      var ctl = ctls[i];
      var name = ctl.getAttribute('data-fieldname');
      if (!name || seen[name]) continue;
      seen[name] = true;
      var fieldtype = ctl.getAttribute('data-fieldtype') || '';
      var input = ctl.querySelector('input, textarea, select');
      var labelEl = ctl.querySelector('.control-label, label');
      var label = clip(labelEl ? labelEl.textContent : name, 120);
      out.push({
        fieldname: name,
        label: label,
        fieldtype: fieldtype,
        value: readValue(ctl, input, fieldtype, name, label)
      });
    }
    return out;
  }

  function readButtons(modal) {
    var out = [];
    var btns = modal.querySelectorAll('.modal-footer button, .modal-footer .btn, .modal-actions button');
    for (var i = 0; i < btns.length; i++) {
      var b = btns[i];
      if (b.hidden || b.style.display === 'none') continue;
      var label = clip(b.textContent, 80);
      if (label && out.indexOf(label) === -1) out.push(label);
    }
    return out;
  }

  function snapshot(modal) {
    var titleEl = modal.querySelector('.modal-title');
    var title = clip(titleEl ? titleEl.textContent : '', 200);
    var fields = readFields(modal);
    var buttons = readButtons(modal);
    if (!fields.length) {
      // msgprint / confirm style dialog: expose the body text instead
      var body = modal.querySelector('.msgprint, .modal-body');
      var text = clip(body ? body.textContent : '', 300);
      if (text) return { title: title, fields: [], buttons: buttons, message: text };
    }
    return { title: title, fields: fields, buttons: buttons };
  }

  function sweep() {
    tracked = tracked.filter(function (el) {
      if (isOpen(el)) return true;
      el.removeAttribute('data-huf-dd-seen');
      return false;
    });
  }

  function capture(modal) {
    if (!isOpen(modal) || tracked.indexOf(modal) !== -1) return;
    tracked.push(modal);
    modal.setAttribute('data-huf-dd-seen', '1');
    var snap = snapshot(modal);
    snap.run_active = runActive;
    unreported.push(snap);
    if (unreported.length > 20) unreported.shift();
  }

  function schedule(modal) {
    if (isOwn(modal) || modal.getAttribute('data-huf-dd-pending') === '1') return;
    modal.setAttribute('data-huf-dd-pending', '1');
    // Frappe appends the modal first, then populates and shows it
    var id = setTimeout(function () {
      timers = timers.filter(function (t) { return t !== id; });
      modal.removeAttribute('data-huf-dd-pending');
      capture(modal);
    }, CAPTURE_DELAY_MS);
    timers.push(id);
  }

  function discover() {
    sweep();
    var shown = document.querySelectorAll('.modal.show');
    for (var i = 0; i < shown.length; i++) {
      if (!isOwn(shown[i]) && tracked.indexOf(shown[i]) === -1) schedule(shown[i]);
    }
  }

  function onMutations(mutations) {
    for (var i = 0; i < mutations.length; i++) {
      var added = mutations[i].addedNodes;
      for (var j = 0; j < added.length; j++) {
        var n = added[j];
        if (n.nodeType !== 1) continue;
        if (n.matches && n.matches('.modal')) schedule(n);
        if (n.querySelectorAll) {
          var inner = n.querySelectorAll('.modal');
          for (var k = 0; k < inner.length; k++) schedule(inner[k]);
        }
      }
      if (mutations[i].type === 'attributes' && mutations[i].target.classList &&
          mutations[i].target.classList.contains('modal')) {
        schedule(mutations[i].target);
      }
    }
    discover();
  }

  function start() {
    if (started) return;
    if (!document.body) {
      document.addEventListener('DOMContentLoaded', start, { once: true });
      return;
    }
    started = true;
    observer = new MutationObserver(onMutations);
    observer.observe(document.body, {
      childList: true, subtree: true, attributes: true, attributeFilter: ['class']
    });
    discover();
  }

  function stop() {
    if (observer) observer.disconnect();
    observer = null;
    started = false;
    timers.forEach(clearTimeout);
    timers = [];
    tracked.forEach(function (el) {
      el.removeAttribute('data-huf-dd-seen');
      el.removeAttribute('data-huf-dd-pending');
    });
    tracked = [];
    unreported = [];
  }

  function getOpenDialogs() {
    var shown = document.querySelectorAll('.modal.show');
    var out = [];
    for (var i = 0; i < shown.length; i++) {
      if (!isOpen(shown[i])) continue;
      var s = snapshot(shown[i]);
      out.push({ title: s.title, fields: s.fields, buttons: s.buttons });
    }
    return out;
  }

  function drainUnreported() {
    var out = unreported;
    unreported = [];
    return out;
  }

  function summary() {
    var dialogs = getOpenDialogs();
    if (!dialogs.length) return '';
    var parts = dialogs.map(function (d) {
      var s = 'Dialog "' + (d.title || 'untitled') + '"';
      if (d.fields.length) {
        s += ' fields: ' + d.fields.map(function (f) {
          var v = f.value === '' || f.value == null ? '(empty)' : f.value;
          return f.label + '=' + v;
        }).join('; ');
      }
      if (d.buttons.length) s += ' buttons: ' + d.buttons.join(', ');
      return s;
    });
    var text = 'Open dialogs: ' + parts.join(' | ');
    return text.length > SUMMARY_MAX ? text.slice(0, SUMMARY_MAX - 1) + '…' : text;
  }

  window.hufDeskaiDialogs = {
    start: start,
    stop: stop,
    getOpenDialogs: getOpenDialogs,
    drainUnreported: drainUnreported,
    setRunActive: function (active) { runActive = !!active; },
    summary: summary
  };

})();
