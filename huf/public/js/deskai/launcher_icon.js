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
	function mark() {
		var id = 'hufdl' + (++uid);
		var wrap = document.createElement('span');
		wrap.className = 'huf-deskai-mark huf-deskai-mark--icon';
		wrap.setAttribute('aria-hidden', 'true');
		var svg = svgEl('svg', { viewBox: '0 0 24 24', class: 'huf-deskai-icon', focusable: 'false' });
		var defs = svgEl('defs');
		var grad = svgEl('linearGradient', { id: id, x1: '0', y1: '0', x2: '1', y2: '1' });
		grad.appendChild(svgEl('stop', { offset: '0', 'stop-color': '#ffffff' }));
		grad.appendChild(svgEl('stop', { offset: '1', 'stop-color': '#ffe3d3' }));
		defs.appendChild(grad);
		svg.appendChild(defs);
		svg.appendChild(svgEl('path', {
			class: 'huf-deskai-icon-bubble', fill: 'url(#' + id + ')',
			d: 'M20 2H4C2.9 2 2 2.9 2 4V22L6 18H20C21.1 18 22 17.1 22 16V4C22 2.9 21.1 2 20 2Z',
		}));
		// four-point spark inside the bubble
		svg.appendChild(svgEl('path', {
			class: 'huf-deskai-icon-spark',
			d: 'M12 5.2L13.5 9.5L17.8 11L13.5 12.5L12 16.8L10.5 12.5L6.2 11L10.5 9.5Z',
		}));
		// small secondary spark, upper right
		svg.appendChild(svgEl('path', {
			class: 'huf-deskai-icon-spark-sm',
			d: 'M16.4 4.6L17 6.2L18.6 6.8L17 7.4L16.4 9L15.8 7.4L14.2 6.8L15.8 6.2Z',
		}));
		wrap.appendChild(svg);
		return wrap;
	}

	// Unread/attachment count badge on el (launcher). n<=0 hides it; n>9 shows "9+".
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
		b.hidden = count === 0;
		b.textContent = count > 9 ? '9+' : String(count);
		if (count) el.setAttribute('data-unread', String(count)); else el.removeAttribute('data-unread');
		return b;
	}

	// Busy state (agent working): rotating ring + faster spark. el = launcher or mark.
	function setBusy(el, busy) {
		if (!el) return;
		el.classList.toggle('huf-deskai-busy', !!busy);
		if (busy) el.setAttribute('aria-busy', 'true'); else el.removeAttribute('aria-busy');
	}

	window.hufDeskaiLauncher = { mark: mark, badge: badge, setBusy: setBusy };
})();
