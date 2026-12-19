/* Huf DeskAI markdown renderer loader. Plain script, no imports.
 * Exposes window.hufDeskaiRender = { render(el, markdown), fallback(el, markdown), ready() }.
 *
 * render() draws immediately with a small safe renderer, then lazy-loads the full renderer
 * (/assets/huf/embed/deskai-render.js: tables, code with copy, mermaid, Expand viewer) on first use and
 * upgrades the element in place. If the bundle cannot load, the safe output simply stays.
 * Untrusted text is only ever inserted with textContent / createElement, never innerHTML. */
(function () {
	'use strict';
	if (window.hufDeskaiRender) return;

	var BUNDLE = '/assets/huf/embed/deskai-render.js';
	var scriptSrc = (document.currentScript && document.currentScript.src) || '';
	var vMatch = /[?&]v=([^&]+)/.exec(scriptSrc);
	var bundleUrl = BUNDLE + (vMatch ? '?v=' + vMatch[1] : '');
	var libPromise = null;
	var failed = false;
	var importer = function (url) { return import(url); };
	var states = typeof WeakMap === 'function' ? new WeakMap() : null;

	function loadLib() {
		if (failed) return Promise.reject(new Error('deskai-render unavailable'));
		if (!libPromise) {
			libPromise = Promise.resolve().then(function () { return importer(bundleUrl); }).catch(function (e) { failed = true; libPromise = null; throw e; });
		}
		return libPromise;
	}

	/* ---------- safe minimal markdown -> DOM ---------- */

	function node(tag, text) {
		var n = document.createElement(tag);
		if (text != null) n.textContent = text;
		return n;
	}

	function safeHref(url) {
		var u = String(url || '').trim();
		if (/^(https?:|mailto:)/i.test(u) || /^\/(?!\/)/.test(u) || /^#/.test(u)) return u;
		return '';
	}

	// Inline: `code`, [text](url), **bold**, __bold__, *italic*, _italic_.
	var INLINE_SRC = /`([^`\n]+)`|\[([^\]\n]+)\]\(([^)\s]+)\)|\*\*([^*\n]+)\*\*|__([^_\n]+)__|\*([^*\n]+)\*|(?:^|\b)_([^_\n]+)_(?=\b|$)/;

	function inline(parent, text) {
		var last = 0, m;
		// own regex per call: inline() recurses and a shared /g regex would reset lastIndex
		var INLINE = new RegExp(INLINE_SRC.source, 'g');
		while ((m = INLINE.exec(text))) {
			if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
			var el;
			if (m[1] != null) el = node('code', m[1]);
			else if (m[2] != null) {
				var href = safeHref(m[3]);
				if (href) {
					el = node('a');
					el.href = href;
					el.target = '_blank';
					el.rel = 'noopener noreferrer';
					inline(el, m[2]);
				} else {
					el = document.createTextNode(m[0]);
				}
			} else if (m[4] != null || m[5] != null) { el = node('strong'); inline(el, m[4] != null ? m[4] : m[5]); }
			else { el = node('em'); inline(el, m[6] != null ? m[6] : m[7]); }
			parent.appendChild(el);
			last = INLINE.lastIndex;
		}
		if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
	}

	function splitRow(line) {
		var s = line.trim();
		if (s.charAt(0) === '|') s = s.slice(1);
		if (s.charAt(s.length - 1) === '|') s = s.slice(0, -1);
		return s.split('|').map(function (c) { return c.trim(); });
	}
	var TABLE_SEP = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/;
	var LIST_ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;

	var styled = false;
	function fallbackStyles() {
		if (styled || document.getElementById('huf-dsr-fallback-style')) { styled = true; return; }
		styled = true;
		var s = document.createElement('style');
		s.id = 'huf-dsr-fallback-style';
		s.textContent = '.huf-dsr-fallback{max-width:100%;overflow-wrap:anywhere}' +
			'.huf-dsr-fallback p,.huf-dsr-fallback ul,.huf-dsr-fallback ol,.huf-dsr-fallback pre{margin:0 0 .6em}' +
			'.huf-dsr-fallback ul{list-style:disc;padding-left:1.4em}.huf-dsr-fallback ol{list-style:decimal;padding-left:1.4em}' +
			'.huf-dsr-fallback pre{overflow:auto;padding:8px 10px;border:1px solid var(--border-color,#d1d8dd);border-radius:8px;background:var(--control-bg,#f4f5f6);font-size:12px}' +
			'.huf-dsr-fallback .huf-dsr-scroll{overflow-x:auto}.huf-dsr-fallback table{border-collapse:collapse}' +
			'.huf-dsr-fallback th,.huf-dsr-fallback td{border:1px solid var(--border-color,#d1d8dd);padding:3px 7px;text-align:left}';
		document.head.appendChild(s);
	}

	function fallbackRender(el, markdown) {
		fallbackStyles();
		var lines = String(markdown == null ? '' : markdown).replace(/\r\n?/g, '\n').split('\n');
		var frag = document.createDocumentFragment();
		var i = 0;
		while (i < lines.length) {
			var line = lines[i];
			if (!line.trim()) { i++; continue; }

			var fence = /^\s*(```+|~~~+)\s*([\w+-]*)/.exec(line);
			if (fence) {
				var buf = [];
				i++;
				while (i < lines.length && lines[i].trim().indexOf(fence[1]) !== 0) buf.push(lines[i++]);
				i++;
				var pre = node('pre');
				var code = node('code', buf.join('\n'));
				if (fence[2]) code.className = 'language-' + fence[2].replace(/[^\w+-]/g, '');
				pre.appendChild(code);
				frag.appendChild(pre);
				continue;
			}

			var h = /^(#{1,6})\s+(.*)$/.exec(line);
			if (h) {
				var hn = node('h' + Math.min(6, h[1].length));
				inline(hn, h[2]);
				frag.appendChild(hn);
				i++;
				continue;
			}

			if (line.indexOf('|') !== -1 && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1]) && lines[i + 1].indexOf('-') !== -1) {
				var table = node('table');
				var thead = node('thead'), htr = node('tr');
				splitRow(line).forEach(function (c) { var th = node('th'); inline(th, c); htr.appendChild(th); });
				thead.appendChild(htr);
				table.appendChild(thead);
				var tbody = node('tbody');
				i += 2;
				while (i < lines.length && lines[i].trim() && lines[i].indexOf('|') !== -1) {
					var tr = node('tr');
					splitRow(lines[i]).forEach(function (c) { var td = node('td'); inline(td, c); tr.appendChild(td); });
					tbody.appendChild(tr);
					i++;
				}
				table.appendChild(tbody);
				var wrap = node('div');
				wrap.className = 'huf-dsr-scroll';
				wrap.appendChild(table);
				frag.appendChild(wrap);
				continue;
			}

			var li = LIST_ITEM.exec(line);
			if (li) {
				var ordered = /\d/.test(li[2].charAt(0));
				var list = node(ordered ? 'ol' : 'ul');
				if (ordered) {
					var first = parseInt(li[2], 10);
					if (first !== 1) list.setAttribute('start', String(first));
				}
				var lastItem = null;
				while (i < lines.length && (li = LIST_ITEM.exec(lines[i]))) {
					var itemOrdered = /\d/.test(li[2].charAt(0));
					if (itemOrdered === ordered) {
						lastItem = node('li');
						inline(lastItem, li[3]);
						list.appendChild(lastItem);
						i++;
						continue;
					}
					// A bullet group inside a numbered list is nested in the item above, so the numbering carries on.
					if (!ordered || !lastItem) break;
					var nested = node('ul');
					while (i < lines.length && (li = LIST_ITEM.exec(lines[i])) && !/\d/.test(li[2].charAt(0))) {
						var sub = node('li');
						inline(sub, li[3]);
						nested.appendChild(sub);
						i++;
					}
					lastItem.appendChild(nested);
				}
				frag.appendChild(list);
				continue;
			}

			var para = [];
			while (i < lines.length && lines[i].trim() && !/^\s*(```|~~~|#{1,6}\s)/.test(lines[i]) && !LIST_ITEM.test(lines[i])) para.push(lines[i++]);
			if (!para.length) { para.push(lines[i++]); }
			var p = node('p');
			para.forEach(function (l, idx) {
				if (idx) p.appendChild(node('br'));
				inline(p, l);
			});
			frag.appendChild(p);
		}
		while (el.firstChild) el.removeChild(el.firstChild);
		el.appendChild(frag);
		el.classList.add('huf-dsr', 'huf-dsr-fallback');
		return el;
	}

	/* ---------- public API ---------- */

	function render(el, markdown) {
		if (!el) return Promise.resolve(false);
		var md = markdown == null ? '' : String(markdown);
		var st = states && states.get(el);
		if (st && st.handle) { st.handle.update(md); st.md = md; return Promise.resolve(true); }
		fallbackRender(el, md);
		if (states) states.set(el, { md: md, handle: null });
		return loadLib().then(function (lib) {
			var cur = (states && states.get(el)) || { md: md };
			if (!el.isConnected && !document.contains(el)) return false;
			el.classList.remove('huf-dsr-fallback');
			while (el.firstChild) el.removeChild(el.firstChild);
			var handle = lib.renderMessage(el, cur.md);
			if (states) states.set(el, { md: cur.md, handle: handle });
			return true;
		}, function () { return false; });
	}

	window.hufDeskaiRender = {
		render: render,
		fallback: fallbackRender,
		ready: function () { return loadLib().then(function () { return true; }, function () { return false; }); },
		_bundleUrl: bundleUrl,
		_setImporter: function (fn) { importer = fn; libPromise = null; failed = false; }
	};
})();
