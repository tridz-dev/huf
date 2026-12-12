/* Guards against Frappe swallowing a Save tap: pointerdown blurs a field, the form
 * turns dirty, set_primary_action() rewrites the button's inner HTML, and the node
 * that got pointerdown is detached before pointerup, so no click fires. */
(function (root) {
	"use strict";

	var SELECTOR = ".page-head .page-actions .primary-action";
	var MAX_AGE_MS = 1000;

	function createGuard(opts) {
		opts = opts || {};
		var doc = opts.document || root.document;
		var now = opts.now || function () { return Date.now(); };
		// Form pages only: list/report/workspace pages have their own primary buttons. Frappe
		// names a form's page container after the DocType, so ask the live form for its page.
		var isFormButton = opts.isFormButton || function (el) {
			var frm = root.cur_frm;
			var wrapper = frm && frm.page && frm.page.wrapper;
			wrapper = wrapper && (wrapper[0] || wrapper);
			return !!(wrapper && wrapper.contains && wrapper.contains(el));
		};
		var raf = opts.raf || function (fn) {
			return (root.requestAnimationFrame || function (f) { return setTimeout(f, 16); })(fn);
		};
		var state = null;
		var pending = false;
		var installed = false;

		function inButton(target) {
			try {
				var el = target && target.closest ? target.closest(SELECTOR) : null;
				if (el && !isFormButton(el)) return null;
				return el || null;
			} catch (e) { return null; }
		}

		function isVisible(el) {
			if (!el || !el.isConnected) return false;
			if (typeof el.getClientRects === "function") return el.getClientRects().length > 0;
			return true;
		}

		function findCurrent() {
			var list = doc.querySelectorAll(SELECTOR);
			for (var i = 0; i < list.length; i++) if (isVisible(list[i])) return list[i];
			return null;
		}

		function onDown(e) {
			try {
				var btn = inButton(e.target);
				state = btn ? { button: btn, target: e.target, time: now() } : null;
			} catch (err) { state = null; }
		}

		// Called on pointerup and on the compat mouseup. For touch, the browser fires
		// mousedown (which blurs the field and re-renders the button) only AFTER
		// pointerup/touchend, so the node can still look intact at pointerup and only
		// be detached by mouseup. State is therefore kept until a click, a detach
		// check that finds it detached, or MAX_AGE_MS.
		function check() {
			try {
				var s = state;
				if (!s) return;
				if (now() - s.time >= MAX_AGE_MS) { state = null; return; }
				var intact = s.target.isConnected && s.button.isConnected && s.button.contains(s.target);
				if (intact) return;
				state = null;
				pending = true;
				raf(function () {
					try {
						// A native click may still reach the (kept) button before this frame.
						if (!pending) return;
						pending = false;
						var cur = s.button.isConnected ? s.button : findCurrent();
						if (cur) cur.click();
					} catch (err) { /* ignore */ }
				});
			} catch (err) { state = null; }
		}
		function onUp() { check(); }
		function onMouseUp() { check(); }

		// A real click means the browser handled it; drop state.
		function onClick(e) {
			state = null;
			if (e && inButton(e.target)) pending = false;
		}

		function install() {
			if (installed || !doc) return;
			installed = true;
			doc.addEventListener("pointerdown", onDown, true);
			doc.addEventListener("pointerup", onUp, true);
			doc.addEventListener("mouseup", onMouseUp, true);
			doc.addEventListener("click", onClick, true);
		}

		return { install: install, onDown: onDown, onUp: onUp, onMouseUp: onMouseUp, onClick: onClick, SELECTOR: SELECTOR };
	}

	try {
		if (typeof module !== "undefined" && module.exports) module.exports = { createGuard: createGuard };
		root.huf_createPrimaryActionGuard = createGuard;
		if (root && root.document) {
			if (!root.__huf_primary_action_guard__) {
				root.__huf_primary_action_guard__ = createGuard();
				root.__huf_primary_action_guard__.install();
			}
		}
	} catch (e) { /* never break desk */ }
})(typeof window !== "undefined" ? window : globalThis);
