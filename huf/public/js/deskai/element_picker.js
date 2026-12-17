/* Huf DeskAI element picker (needs element_refs.js loaded first).
 * window.hufDeskaiPicker = { toggle, arm, disarm, isActive, getRefs, removeAt, clear, onChange, renderChips, handleEscape } */
(function () {
  'use strict';
  var MAX = 5, ROOT = '#huf-deskai-root';
  var refs = [], listeners = [], active = false, hl = null, tip = null, lastEl = null;

  function R() { return window.hufDeskaiRefs; }
  function emit() {
    var snap = refs.slice();
    listeners.forEach(function (fn) { try { fn(snap); } catch (e) { console.error('[huf-deskai] picker listener', e); } });
  }
  function inside(el) { return !!(el && el.closest && el.closest(ROOT + ', .huf-dk-pick-ui')); }
  function key(r) { return JSON.stringify(r); }

  function ensureUi() {
    if (hl) return;
    hl = document.createElement('div'); hl.className = 'huf-dk-pick-hl huf-dk-pick-ui'; hl.style.display = 'none';
    tip = document.createElement('div'); tip.className = 'huf-dk-pick-tip huf-dk-pick-ui'; tip.style.display = 'none';
    document.body.appendChild(hl); document.body.appendChild(tip);
  }
  function hide() { if (hl) hl.style.display = 'none'; if (tip) tip.style.display = 'none'; lastEl = null; }
  function show(el) {
    if (!el || !el.getBoundingClientRect || el === lastEl) return;
    ensureUi(); lastEl = el;
    var b = el.getBoundingClientRect();
    hl.style.display = 'block';
    hl.style.left = b.left + 'px'; hl.style.top = b.top + 'px';
    hl.style.width = b.width + 'px'; hl.style.height = b.height + 'px';
    var ref = R().resolveRef(el);
    tip.textContent = R().refLabel(ref);
    tip.style.display = 'block';
    var top = b.top - 26;
    tip.style.left = Math.max(4, b.left) + 'px';
    tip.style.top = (top < 4 ? b.bottom + 4 : top) + 'px';
  }
  function flash(el) {
    show(el);
    if (!active) setTimeout(hide, 350);
  }

  function capture(el) {
    var ref = R().resolveRef(el);
    if (!ref) return false;
    var k = key(ref);
    for (var i = 0; i < refs.length; i++) if (key(refs[i]) === k) { flash(el); return false; }
    if (refs.length >= MAX) return false;
    refs.push(ref);
    flash(el);
    emit();
    return true;
  }

  function onMove(e) { if (inside(e.target)) hide(); else show(e.target); }
  function onClick(e) {
    if (inside(e.target)) return;
    if (!active) return;
    e.preventDefault(); e.stopPropagation();
    capture(e.target);
  }
  function onKey(e) {
    if (e.key === 'Escape' && active) { e.stopPropagation(); disarm(); }
  }

  function arm() {
    if (active) return;
    active = true;
    document.addEventListener('mousemove', onMove, true);
    document.addEventListener('click', onClick, true);
    document.addEventListener('keydown', onKey, true);
    document.body.classList.add('huf-dk-picking');
    emit();
  }
  function disarm() {
    if (!active) return;
    active = false;
    document.removeEventListener('mousemove', onMove, true);
    document.removeEventListener('click', onClick, true);
    document.removeEventListener('keydown', onKey, true);
    document.body.classList.remove('huf-dk-picking');
    hide();
    emit();
  }
  function toggle() { if (active) disarm(); else arm(); return active; }
  function handleEscape() { if (!active) return false; disarm(); return true; }

  function removeAt(i) { if (i >= 0 && i < refs.length) { refs.splice(i, 1); emit(); } }
  function clear() { if (refs.length) { refs = []; emit(); } }

  function renderChips(container) {
    if (!container) return;
    container.replaceChildren();
    container.classList.add('huf-dk-chips');
    refs.forEach(function (ref, i) {
      var chip = document.createElement('span'); chip.className = 'huf-dk-chip';
      var label = document.createElement('span'); label.className = 'huf-dk-chip-label';
      label.textContent = R().refLabel(ref);
      var x = document.createElement('button');
      x.type = 'button'; x.className = 'huf-dk-chip-x'; x.setAttribute('aria-label', 'Remove');
      x.textContent = '×';
      x.addEventListener('click', function (e) { e.stopPropagation(); removeAt(i); });
      chip.appendChild(label); chip.appendChild(x); container.appendChild(chip);
    });
  }

  window.hufDeskaiPicker = {
    toggle: toggle, arm: arm, disarm: disarm, isActive: function () { return active; },
    getRefs: function () { return refs.slice(); }, removeAt: removeAt, clear: clear,
    onChange: function (cb) {
      if (typeof cb !== 'function') return function () {};
      listeners.push(cb);
      return function () { var i = listeners.indexOf(cb); if (i !== -1) listeners.splice(i, 1); };
    },
    renderChips: renderChips, handleEscape: handleEscape
  };
})();
