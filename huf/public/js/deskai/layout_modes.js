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

	var ICONS = {
		float: '<path d="M20 2H4C2.9 2 2 2.9 2 4V22L6 18H20C21.1 18 22 17.1 22 16V4C22 2.9 21.1 2 20 2Z" fill="currentColor" stroke="none"/>',
		dock: '<rect x="3" y="3" width="18" height="18" rx="2" stroke-width="2"/><line x1="15" y1="3" x2="15" y2="21" stroke-width="2"/>',
		focus: '<path d="M8 3H5C3.9 3 3 3.9 3 5V8M16 3H19C20.1 3 21 3.9 21 5V8M8 21H5C3.9 21 3 20.1 3 19V16M16 21H19C20.1 21 21 20.1 21 19V16" stroke-width="2" stroke-linecap="round"/>',
	};
	var LABELS = { float: 'Float', dock: 'Dock', focus: 'Focus' };

	var st = {
		root: null, panel: null, onChange: null, header: null,
		mode: 'float', prev: 'float', collapsed: false, width: DEFAULT_W,
		switcher: null, thumb: null, btns: [], rail: null, edge: null, grip: null,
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

	function svg(name) {
		var s = document.createElementNS(NS, 'svg');
		s.setAttribute('viewBox', '0 0 24 24');
		s.setAttribute('fill', 'none');
		s.setAttribute('stroke', 'currentColor');
		s.setAttribute('aria-hidden', 'true');
		s.innerHTML = ICONS[name];
		return s;
	}

	function buildSwitcher() {
		var sw = document.createElement('span');
		sw.className = 'huf-deskai-mode-switch';
		sw.setAttribute('role', 'group');
		sw.setAttribute('aria-label', 'Assistant layout');
		var thumb = document.createElement('span');
		thumb.className = 'huf-deskai-mode-thumb';
		sw.appendChild(thumb);
		st.btns = MODES.map(function (m) {
			var b = document.createElement('button');
			b.type = 'button';
			b.className = 'huf-deskai-mode-btn';
			b.setAttribute('data-mode', m);
			b.setAttribute('aria-label', LABELS[m] + ' layout');
			b.title = LABELS[m];
			b.appendChild(svg(m));
			b.addEventListener('click', function () { api.set(m); });
			sw.appendChild(b);
			return b;
		});
		st.switcher = sw;
		st.thumb = thumb;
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
		var idx = Math.max(0, MODES.indexOf(st.mode));
		st.thumb.style.setProperty('--huf-deskai-thumb-i', String(idx));
		st.btns.forEach(function (b) {
			var on = b.getAttribute('data-mode') === st.mode;
			b.classList.toggle('active', on);
			b.setAttribute('aria-pressed', on ? 'true' : 'false');
		});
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
			st.prev = st.mode === 'focus' ? 'float' : st.mode;
			st.collapsed = false;
			var w = parseInt(load(WIDTH_KEY), 10);
			setWidth(isNaN(w) ? DEFAULT_W : w, false);
			buildSwitcher();
			buildChrome();
			if (st.header) {
				var close = st.header.querySelector('.huf-deskai-close');
				if (close && close.parentNode === st.header) st.header.insertBefore(st.switcher, close);
				else st.header.appendChild(st.switcher);
			}
			st.observer = new MutationObserver(render);
			st.observer.observe(panel, { attributes: true, attributeFilter: ['hidden'] });
			st.keyHandler = function (e) {
				if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === '.' || e.key === '>' || e.code === 'Period')) {
					e.preventDefault();
					api.set(st.mode === 'dock' ? 'float' : 'dock');
				}
			};
			document.addEventListener('keydown', st.keyHandler);
			st.resizeHandler = function () { setWidth(st.width, false); render(); };
			window.addEventListener('resize', st.resizeHandler);
			render();
			return api;
		},
		set: function (mode) {
			if (!st.root || !valid(mode)) return;
			if (mode === st.mode) return;
			if (mode !== 'focus') st.prev = mode;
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
			if (!st.root || !panelOpen() || effective() !== 'focus') return false;
			api.set(st.prev === 'focus' ? 'float' : st.prev);
			return true;
		},
		switcherEl: function () { return st.switcher; },
		destroy: function () {
			if (!st.root) return;
			if (st.observer) st.observer.disconnect();
			document.removeEventListener('keydown', st.keyHandler);
			window.removeEventListener('resize', st.resizeHandler);
			[st.switcher, st.rail, st.edge, st.grip].forEach(function (n) { if (n && n.parentNode) n.parentNode.removeChild(n); });
			MODES.forEach(function (m) { st.root.classList.remove('huf-deskai-mode-' + m); });
			st.root.classList.remove('huf-deskai-collapsed');
			document.body.classList.remove('huf-deskai-docked', 'huf-deskai-docked-rail', 'huf-deskai-focus');
			st.root = st.panel = null;
		},
	};

	window.hufDeskaiLayout = api;
})();
