/* Huf DeskAI launcher icon: restores the original speech-bubble-with-spark mark.
 * Plain script, no imports. Exposes window.hufDeskaiLauncher. Styles: css/deskai_launcher.css */
(function () {
	'use strict';
	var SVG_NS = 'http://www.w3.org/2000/svg';
	var uid = 0;

	function svgEl(name, attrs) {
		var node = document.createElementNS(SVG_NS, name);
		Object.keys(attrs || {}).forEach(function (k) { node.setAttribute(k, attrs[k]); });
		return node;
	}

	// Returns a span.huf-deskai-mark.huf-deskai-mark--icon holding the inline SVG (drop-in for the "H" span).
	// Flat glyph: a solid speech bubble with one centred four-point spark.
	function mark() {
		var wrap = document.createElement('span');
		wrap.className = 'huf-deskai-mark huf-deskai-mark--icon';
		wrap.setAttribute('aria-hidden', 'true');
		var svg = svgEl('svg', { viewBox: '0 0 24 24', class: 'huf-deskai-icon', focusable: 'false' });
		svg.appendChild(svgEl('path', {
			class: 'huf-deskai-icon-bubble',
			d: 'M20 2H4C2.9 2 2 2.9 2 4V22L6 18H20C21.1 18 22 17.1 22 16V4C22 2.9 21.1 2 20 2Z',
		}));
		// one four-point spark, centred in the bubble body (~60% scale, 8px across at 24px)
		svg.appendChild(svgEl('path', {
			class: 'huf-deskai-icon-spark',
			d: 'M12 6L13.1 8.9L16 10L13.1 11.1L12 14L10.9 11.1L8 10L10.9 8.9Z',
		}));
		wrap.appendChild(svg);
		return wrap;
	}

	// Keeps aria-label and the tooltip in step with busy / unread state. The base label is captured once.
	function syncLabel(el) {
		if (!el.hasAttribute('data-base-label')) el.setAttribute('data-base-label', el.getAttribute('aria-label') || 'Open Huf assistant');
		var base = el.getAttribute('data-base-label');
		var busy = el.classList.contains('huf-deskai-busy');
		var n = Number(el.getAttribute('data-unread')) || 0;
		if (el.hasAttribute('data-tip') || el.hasAttribute('data-base-tip')) {
			if (!el.hasAttribute('data-base-tip')) el.setAttribute('data-base-tip', el.getAttribute('data-tip'));
			el.setAttribute('data-tip', busy ? 'Huf is working\u2026' : el.getAttribute('data-base-tip'));
		}
		el.setAttribute('aria-label', busy ? 'Huf is working\u2026' : (n ? base + ', ' + n + ' new' : base));
	}

	// Unread/attachment count badge on el (launcher). n<=0 hides it; n>9 shows "9+".
	// The visual badge is aria-hidden; the launcher's aria-label carries the count.
	function badge(el, n) {
		if (!el) return null;
		var count = Math.max(0, Math.floor(Number(n) || 0));
		var b = el.querySelector(':scope > .huf-deskai-badge');
		if (!b) {
			b = document.createElement('span');
			b.className = 'huf-deskai-badge';
			b.setAttribute('aria-hidden', 'true');
			el.appendChild(b);
		}
		var wasHidden = b.hidden || !el.hasAttribute('data-unread');
		b.hidden = count === 0;
		b.textContent = count > 9 ? '9+' : String(count);
		// pop only on first appearance, not on every count change
		b.classList.toggle('huf-deskai-badge--pop', count > 0 && wasHidden);
		if (count) el.setAttribute('data-unread', String(count)); else el.removeAttribute('data-unread');
		syncLabel(el);
		return b;
	}

	// Busy state (agent working): rotating ring; the spark stays still. el = launcher or mark.
	function setBusy(el, busy) {
		if (!el) return;
		el.classList.toggle('huf-deskai-busy', !!busy);
		if (busy) el.setAttribute('aria-busy', 'true'); else el.removeAttribute('aria-busy');
		if (el.tagName === 'BUTTON') syncLabel(el);
	}

	window.hufDeskaiLauncher = { mark: mark, badge: badge, setBusy: setBusy };
})();
