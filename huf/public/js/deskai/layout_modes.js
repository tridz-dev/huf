/* Huf DeskAI layout modes: float | dock | focus. Plain script, no imports.
 * window.hufDeskaiLayout.init(root, panel, { onChange, headerEl }) */
(function () {
	'use strict';
	var KEY = 'huf_deskai_layout';
	var WIDTH_KEY = 'huf_deskai_dock_width';
	var MODES = ['float', 'dock', 'focus'];
	var MOBILE_MAX = 640;
	var MIN_W = 320;
	var MAX_W = 720;
	var DEFAULT_W = 400;
	var NS = 'http://www.w3.org/2000/svg';

	var PREV_KEY = 'huf_deskai_layout_prev';
	var NARROW_PANEL = 360;
	var NARROW_VIEWPORT = 480;

	var ICONS = {
		float: '<path d="M20 2H4C2.9 2 2 2.9 2 4V22L6 18H20C21.1 18 22 17.1 22 16V4C22 2.9 21.1 2 20 2Z" fill="currentColor" stroke="none"/>',
		dock: '<rect x="3" y="3" width="18" height="18" rx="2" stroke-width="2"/><line x1="15" y1="3" x2="15" y2="21" stroke-width="2"/>',
		focus: '<path d="M8 3H5C3.9 3 3 3.9 3 5V8M16 3H19C20.1 3 21 3.9 21 5V8M8 21H5C3.9 21 3 20.1 3 19V16M16 21H19C20.1 21 21 20.1 21 19V16" stroke-width="2" stroke-linecap="round"/>',
		caret: '<path d="M6 9l6 6 6-6" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
		check: '<path d="M5 12.5l4.5 4.5L19 7.5" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
		more: '<circle cx="5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
		exit: '<path d="M8 3v3a2 2 0 0 1-2 2H3M21 8h-3a2 2 0 0 1-2-2V3M3 16h3a2 2 0 0 1 2 2v3M16 21v-3a2 2 0 0 1 2-2h3" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
		history: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M3 3v5h5M12 7v5l4 2" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>',
	};
	var LABELS = { float: 'Floating', dock: 'Dock right', focus: 'Full screen' };

	var st = {
		root: null, panel: null, onChange: null, header: null,
		mode: 'float', prev: 'float', collapsed: false, width: DEFAULT_W,
		switcher: null, trigger: null, seg: null, segBtns: [], exitBtn: null, moreBtn: null, menu: null, menuOpener: null,
		narrow: false, panelW: 0, ro: null, outside: null,
		rail: null, edge: null, grip: null,
		observer: null, keyHandler: null, resizeHandler: null,
	};

	function store(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* ignore */ } }
	function load(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
	function valid(m) { return MODES.indexOf(m) !== -1; }
	function isMobile() { return typeof window.innerWidth === 'number' && window.innerWidth < MOBILE_MAX; }
	function effective() { return st.mode === 'dock' && isMobile() ? 'focus' : st.mode; }
	function panelOpen() { return !!st.panel && !st.panel.hidden; }
	function clampW(w) {
		var max = Math.max(MIN_W, Math.min(MAX_W, (window.innerWidth || MAX_W) - 240));
		return Math.round(Math.max(MIN_W, Math.min(max, w)));
	}
	function availableModes() { return isMobile() ? ['float', 'focus'] : MODES.slice(); }

	function svg(name) {
		var s = document.createElementNS(NS, 'svg');
		s.setAttribute('viewBox', '0 0 24 24');
		s.setAttribute('fill', 'none');
		s.setAttribute('stroke', 'currentColor');
		s.setAttribute('aria-hidden', 'true');
		s.innerHTML = ICONS[name];
		return s;
	}

	function btn(cls, label) {
		var b = document.createElement('button');
		b.type = 'button';
		b.className = cls;
		if (label) b.setAttribute('aria-label', label);
		return b;
	}

	function span(cls, text) {
		var n = document.createElement('span');
		n.className = cls;
		if (text) n.textContent = text;
		return n;
	}

	function historyButton() { return st.header ? st.header.querySelector('.huf-dh-open') : null; }

	function buildSwitcher() {
		var sw = span('huf-deskai-mode-switch');
		sw.setAttribute('role', 'group');
		sw.setAttribute('aria-label', 'Assistant layout');

		// One button for the current layout: its icon plus a caret; opens the layout menu.
		var trigger = btn('huf-deskai-lm-trigger');
		trigger.setAttribute('aria-haspopup', 'menu');
		trigger.setAttribute('aria-expanded', 'false');
		trigger.addEventListener('click', function () { toggleMenu(trigger); });
		trigger.addEventListener('keydown', function (e) {
			if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); openMenu(trigger); }
		});

		// Full screen: all layouts as a labelled segmented control, plus a clear way out.
		var seg = document.createElement('div');
		seg.className = 'huf-deskai-lm-seg';
		seg.setAttribute('role', 'radiogroup');
		seg.setAttribute('aria-label', 'Layout');
		st.segBtns = MODES.map(function (m) {
			var b = btn('huf-deskai-lm-seg-btn');
			b.setAttribute('role', 'radio');
			b.setAttribute('data-mode', m);
			b.appendChild(svg(m));
			b.appendChild(span('huf-deskai-lm-label', LABELS[m]));
			b.addEventListener('click', function () { api.set(m); });
			seg.appendChild(b);
			return b;
		});
		var exitBtn = btn('huf-deskai-lm-exit');
		exitBtn.appendChild(svg('exit'));
		exitBtn.appendChild(span('huf-deskai-lm-label', 'Exit full screen'));
		exitBtn.addEventListener('click', function () { exitFull(); });

		// Narrow panels: History and the layouts move behind one more button.
		var more = btn('huf-deskai-lm-more', 'More options');
		more.title = 'More options';
		more.setAttribute('aria-haspopup', 'menu');
		more.setAttribute('aria-expanded', 'false');
		more.appendChild(svg('more'));
		more.addEventListener('click', function () { toggleMenu(more); });
		more.addEventListener('keydown', function (e) {
			if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); openMenu(more); }
		});

		sw.append(trigger, seg, exitBtn, more);

		var menu = document.createElement('div');
		menu.className = 'huf-deskai-lm-menu';
		menu.setAttribute('role', 'menu');
		menu.setAttribute('aria-label', 'Layout');
		menu.hidden = true;
		menu.addEventListener('keydown', onMenuKey);

		st.switcher = sw;
		st.trigger = trigger;
		st.seg = seg;
		st.exitBtn = exitBtn;
		st.moreBtn = more;
		st.menu = menu;
	}

	function menuItems() {
		return Array.prototype.slice.call(st.menu.querySelectorAll('[role^="menuitem"]'));
	}

	function menuRow(role, iconName, label, checked) {
		var b = btn('huf-deskai-lm-item');
		b.setAttribute('role', role);
		b.setAttribute('tabindex', '-1');
		var ic = span('huf-deskai-lm-ic');
		ic.appendChild(svg(iconName));
		b.appendChild(ic);
		b.appendChild(span('huf-deskai-lm-text', label));
		if (role === 'menuitemradio') {
			b.setAttribute('aria-checked', checked ? 'true' : 'false');
			var ck = span('huf-deskai-lm-check');
			if (checked) ck.appendChild(svg('check'));
			b.appendChild(ck);
		}
		return b;
	}

	function fillMenu() {
		st.menu.replaceChildren();
		var narrow = st.narrow;
		var hist = narrow ? historyButton() : null;
		if (hist) {
			var h = menuRow('menuitem', 'history', 'History');
			h.addEventListener('click', function () { closeMenu(false); hist.click(); });
			st.menu.appendChild(h);
			var sep = document.createElement('div');
			sep.className = 'huf-deskai-lm-sep';
			sep.setAttribute('role', 'separator');
			st.menu.appendChild(sep);
		}
		availableModes().forEach(function (m) {
			var r = menuRow('menuitemradio', m, LABELS[m], m === st.mode);
			r.setAttribute('data-mode', m);
			r.addEventListener('click', function () { closeMenu(false); api.set(m); focusAfterChange(); });
			st.menu.appendChild(r);
		});
		if (narrow && effective() === 'focus') {
			var x = menuRow('menuitem', 'exit', 'Exit full screen');
			x.addEventListener('click', function () { closeMenu(false); exitFull(); });
			st.menu.appendChild(x);
		}
		var hint = document.createElement('div');
		hint.className = 'huf-deskai-lm-hint';
		hint.setAttribute('role', 'presentation');
		var kbd = document.createElement('kbd');
		kbd.textContent = 'Shift+Alt+M';
		hint.append(kbd, document.createTextNode(' cycles modes'));
		st.menu.appendChild(hint);
	}

	function openMenu(opener) {
		if (!st.menu || !panelOpen()) return;
		fillMenu();
		st.menu.hidden = false;
		st.menuOpener = opener;
		opener.setAttribute('aria-expanded', 'true');
		opener.classList.add('is-open');
		if (!st.outside) {
			st.outside = function (ev) {
				if (st.menu.contains(ev.target) || (st.menuOpener && st.menuOpener.contains(ev.target))) return;
				closeMenu(false);
			};
			document.addEventListener('click', st.outside, true);
		}
		var items = menuItems();
		var cur = st.menu.querySelector('[aria-checked="true"]') || items[0];
		if (cur) cur.focus();
	}

	function closeMenu(focus) {
		if (!st.menu || st.menu.hidden) return false;
		st.menu.hidden = true;
		var op = st.menuOpener;
		st.menuOpener = null;
		[st.trigger, st.moreBtn].forEach(function (b) {
			b.setAttribute('aria-expanded', 'false');
			b.classList.remove('is-open');
		});
		if (st.outside) { document.removeEventListener('click', st.outside, true); st.outside = null; }
		if (focus && op && op.offsetParent !== null) op.focus();
		else if (focus && op) op.focus();
		return true;
	}

	function toggleMenu(opener) {
		if (st.menu.hidden) openMenu(opener); else closeMenu(true);
	}

	function onMenuKey(e) {
		var items = menuItems();
		var i = items.indexOf(document.activeElement);
		if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeMenu(true); return; }
		if (e.key === 'ArrowDown') { e.preventDefault(); items[(i + 1) % items.length].focus(); }
		else if (e.key === 'ArrowUp') { e.preventDefault(); items[(i <= 0 ? items.length : i) - 1].focus(); }
		else if (e.key === 'Home') { e.preventDefault(); items[0].focus(); }
		else if (e.key === 'End') { e.preventDefault(); items[items.length - 1].focus(); }
		else if (e.key === 'Tab') { closeMenu(true); }
	}

	function focusAfterChange() {
		var target = effective() === 'focus' && !st.narrow ? st.exitBtn : (st.narrow ? st.moreBtn : st.trigger);
		if (target) target.focus();
	}

	function exitFull() {
		if (st.mode !== 'focus') return;
		api.set(st.prev === 'focus' || !valid(st.prev) ? 'float' : st.prev);
		focusAfterChange();
	}

	function composerHasText() {
		var areas = st.panel ? st.panel.querySelectorAll('textarea') : [];
		for (var i = 0; i < areas.length; i++) if (String(areas[i].value || '').trim()) return true;
		return false;
	}

	function measureNarrow() {
		var vw = typeof window.innerWidth === 'number' ? window.innerWidth : 9999;
		return vw <= NARROW_VIEWPORT || (st.panelW > 0 && st.panelW < NARROW_PANEL);
	}

	function applyNarrow() {
		if (!st.panel) return;
		var n = measureNarrow();
		if (n === st.narrow && st.panel.classList.contains('huf-deskai-narrow') === n) return;
		st.narrow = n;
		st.panel.classList.toggle('huf-deskai-narrow', n);
		if (!st.menu.hidden) { var op = st.menuOpener; closeMenu(false); if (op) openMenu(n ? st.moreBtn : st.trigger); }
	}

	function onPanelResize(entries) {
		var e = entries && entries[0];
		var w = 0;
		if (e && e.borderBoxSize && e.borderBoxSize[0]) w = e.borderBoxSize[0].inlineSize;
		else if (e && e.contentRect) w = e.contentRect.width;
		else if (st.panel) w = st.panel.offsetWidth;
		if (w > 0) st.panelW = w;
		applyNarrow();
	}

	function buildChrome() {
		var rail = document.createElement('button');
		rail.type = 'button';
		rail.className = 'huf-deskai-rail';
		rail.hidden = true;
		rail.setAttribute('aria-label', 'Expand Huf assistant');
		rail.title = 'Open assistant';
		rail.appendChild(svg('float'));
		rail.addEventListener('click', function () { api.toggleCollapse(); });
		st.rail = rail;

		var edge = document.createElement('button');
		edge.type = 'button';
		edge.className = 'huf-deskai-dock-edge';
		edge.setAttribute('aria-label', 'Collapse panel');
		edge.title = 'Collapse panel';
		edge.textContent = '›';
		edge.addEventListener('click', function () { api.toggleCollapse(); });
		st.edge = edge;

		var grip = document.createElement('div');
		grip.className = 'huf-deskai-dock-grip';
		grip.setAttribute('role', 'separator');
		grip.setAttribute('aria-orientation', 'vertical');
		grip.setAttribute('aria-label', 'Resize panel');
		grip.addEventListener('mousedown', startResize);
		st.grip = grip;

		st.root.appendChild(rail);
		st.panel.appendChild(edge);
		st.panel.appendChild(grip);
	}

	function startResize(e) {
		e.preventDefault();
		var startX = e.clientX;
		var startW = st.width;
		st.root.classList.add('huf-deskai-resizing');
		function move(ev) { setWidth(startW + (startX - ev.clientX), false); }
		function up() {
			document.removeEventListener('mousemove', move);
			document.removeEventListener('mouseup', up);
			st.root.classList.remove('huf-deskai-resizing');
			store(WIDTH_KEY, String(st.width));
		}
		document.addEventListener('mousemove', move);
		document.addEventListener('mouseup', up);
	}

	function setWidth(w, persist) {
		st.width = clampW(w);
		document.documentElement.style.setProperty('--huf-deskai-dock-w', st.width + 'px');
		if (persist) store(WIDTH_KEY, String(st.width));
	}

	function render() {
		if (!st.root) return;
		var eff = effective();
		var open = panelOpen();
		var docked = eff === 'dock' && open;
		var collapsed = docked && st.collapsed;
		var cls = st.root.classList;
		MODES.forEach(function (m) { cls.toggle('huf-deskai-mode-' + m, open && eff === m); });
		cls.toggle('huf-deskai-collapsed', collapsed);
		var bc = document.body.classList;
		bc.toggle('huf-deskai-docked', docked && !collapsed);
		bc.toggle('huf-deskai-docked-rail', collapsed);
		bc.toggle('huf-deskai-focus', eff === 'focus' && open);
		st.rail.hidden = !collapsed;
		st.edge.hidden = !(docked && !collapsed);
		st.grip.hidden = !(docked && !collapsed);
		st.panel.classList.toggle('huf-deskai-lm-full', eff === 'focus');
		st.segBtns.forEach(function (b) {
			var on = b.getAttribute('data-mode') === eff;
			b.classList.toggle('active', on);
			b.setAttribute('aria-checked', on ? 'true' : 'false');
		});
		var label = LABELS[eff];
		st.trigger.replaceChildren(svg(eff), svg('caret'));
		st.trigger.setAttribute('aria-label', 'Layout: ' + label + '. Change layout');
		st.trigger.title = 'Layout: ' + label;
		if (!open) closeMenu(false);
		st.panel.setAttribute('aria-modal', eff === 'focus' && open ? 'true' : 'false');
	}

	function emit() {
		if (typeof st.onChange === 'function') {
			try { st.onChange(st.mode, effective()); } catch (e) { /* ignore */ }
		}
	}

	var api = {
		init: function (root, panel, opts) {
			if (st.root) api.destroy();
			opts = opts || {};
			st.root = root;
			st.panel = panel;
			st.onChange = opts.onChange || null;
			st.header = opts.headerEl || null;
			var saved = load(KEY);
			st.mode = valid(saved) ? saved : 'float';
			var savedPrev = load(PREV_KEY);
			st.prev = st.mode !== 'focus' ? st.mode : (valid(savedPrev) && savedPrev !== 'focus' ? savedPrev : 'float');
			st.collapsed = false;
			var w = parseInt(load(WIDTH_KEY), 10);
			setWidth(isNaN(w) ? DEFAULT_W : w, false);
			buildSwitcher();
			buildChrome();
			st.panel.appendChild(st.menu);
			if (st.header) {
				var close = st.header.querySelector('.huf-deskai-close');
				if (close && close.parentNode === st.header) st.header.insertBefore(st.switcher, close);
				else st.header.appendChild(st.switcher);
			}
			st.observer = new MutationObserver(render);
			st.observer.observe(panel, { attributes: true, attributeFilter: ['hidden'] });
			st.keyHandler = function (e) {
				if (e.shiftKey && e.altKey && !e.ctrlKey && !e.metaKey && (e.code === 'KeyM' || String(e.key).toLowerCase() === 'm') && panelOpen()) {
					e.preventDefault();
					var list = availableModes();
					var at = list.indexOf(effective());
					api.set(list[(at + 1) % list.length]);
					return;
				}
				if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === '.' || e.key === '>' || e.code === 'Period')) {
					e.preventDefault();
					api.set(st.mode === 'dock' ? 'float' : 'dock');
				}
			};
			document.addEventListener('keydown', st.keyHandler);
			st.resizeHandler = function () { setWidth(st.width, false); applyNarrow(); render(); };
			window.addEventListener('resize', st.resizeHandler);
			st.panelW = 0;
			st.narrow = false;
			if (typeof window.ResizeObserver === 'function') {
				st.ro = new window.ResizeObserver(onPanelResize);
				st.ro.observe(panel);
			}
			applyNarrow();
			render();
			return api;
		},
		set: function (mode) {
			if (!st.root || !valid(mode)) return;
			if (mode === st.mode) return;
			if (mode === 'focus' && st.mode !== 'focus') { st.prev = st.mode; store(PREV_KEY, st.prev); }
			else if (mode !== 'focus') { st.prev = mode; store(PREV_KEY, mode); }
			st.mode = mode;
			st.collapsed = false;
			store(KEY, mode);
			render();
			emit();
		},
		get: function () { return st.mode; },
		effective: function () { return effective(); },
		isCollapsed: function () { return st.collapsed; },
		toggleCollapse: function () {
			if (!st.root || effective() !== 'dock') return;
			st.collapsed = !st.collapsed;
			render();
			emit();
		},
		handleEscape: function () {
			if (!st.root) return false;
			if (closeMenu(true)) return true;
			if (!panelOpen() || effective() !== 'focus') return false;
			// A draft in the composer keeps full screen: Escape is consumed so it does not close the panel.
			if (composerHasText()) return true;
			exitFull();
			return true;
		},
		switcherEl: function () { return st.switcher; },
		menuEl: function () { return st.menu; },
		isNarrow: function () { return st.narrow; },
		destroy: function () {
			if (!st.root) return;
			if (st.observer) st.observer.disconnect();
			if (st.ro) { st.ro.disconnect(); st.ro = null; }
			closeMenu(false);
			document.removeEventListener('keydown', st.keyHandler);
			window.removeEventListener('resize', st.resizeHandler);
			[st.switcher, st.menu, st.rail, st.edge, st.grip].forEach(function (n) { if (n && n.parentNode) n.parentNode.removeChild(n); });
			MODES.forEach(function (m) { st.root.classList.remove('huf-deskai-mode-' + m); });
			st.root.classList.remove('huf-deskai-collapsed');
			st.panel.classList.remove('huf-deskai-narrow', 'huf-deskai-lm-full');
			document.body.classList.remove('huf-deskai-docked', 'huf-deskai-docked-rail', 'huf-deskai-focus');
			st.root = st.panel = null;
		},
	};

	window.hufDeskaiLayout = api;
})();
