/* Huf DeskAI build result card: what was built, with Open / Open in new tab links.
 * Plain script, no imports. Exposes window.hufDeskaiResult. Styles: css/deskai_result.css
 *
 * build = { status: 'Completed'|'Failed'|'Running'|..., title, done, total, error,
 *           artefacts: [{ kind, name, status?, app_name?, page_name?, doctype?, route?, undo? }],
 *           onUndo?: function (item), onRetry?: function () }
 * Server source: huf.ai.deskai.app_builder.build_result.get_build_result(build_id). */
(function () {
	'use strict';
	var ICONS = {
		app: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M3 9h18M9 21V9"/>',
		page: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
		doctype: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/>',
		report: '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
		workspace: '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
		dashboard: '<path d="M3 12a9 9 0 1 1 18 0"/><path d="M12 12l4-4"/>',
		doc: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M9 13h6M9 17h6"/>',
		fail: '<circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5v.01"/>',
		ok: '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.8 2.8L16 9.5"/>',
	};
	var KIND_ICON = {
		studio_app: 'app', studio_page: 'page', doctype: 'doctype', report: 'report', relative_report: 'report',
		web_page: 'page', workspace: 'workspace', dashboard: 'dashboard', desk_page: 'workspace', form: 'doc', list: 'doctype', builder_page: 'page',
	};
	var KIND_LABEL = {
		studio_app: 'Studio app', studio_page: 'Studio page', doctype: 'DocType', report: 'Report', relative_report: 'Report',
		web_page: 'Web Page', workspace: 'Workspace', dashboard: 'Dashboard', desk_page: 'Desk page', form: 'Document', list: 'List', builder_page: 'Website page',
	};
	// Higher wins the primary "Open ..." button; Studio pages first, as the brief asks.
	var PRIORITY = { studio_page: 6, studio_app: 5, workspace: 4, web_page: 3, builder_page: 3, dashboard: 3, desk_page: 3, report: 2, relative_report: 2, doctype: 1, list: 1, form: 1 };

	function slug(text) { return String(text == null ? '' : text).trim().toLowerCase().replace(/\s+/g, '-'); }
	function seg(text) {
		var value = String(text == null ? '' : text).trim();
		return value && value !== '.' && value !== '..' ? encodeURIComponent(value) : '';
	}
	function join(prefix, parts) {
		var clean = parts.map(seg);
		return clean.every(Boolean) ? prefix + clean.join('/') : null;
	}

	/* Map a built artefact to {href, label, kind, external?} or null when no safe link exists.
	 * Desk routes are /desk/..., Studio editor routes /studio/app/<app>/<page>. */
	function routeFor(item) {
		if (!item || typeof item !== 'object') return null;
		var kind = String(item.kind || '');
		var name = item.name;
		var href = null;
		if (kind === 'studio_page' || (kind === 'studio_app' && item.page_name)) {
			href = join('/studio/app/', [item.app_name || item.studio_app, item.page_name || name]);
		} else if (kind === 'studio_app') {
			href = join('/studio/app/', [item.app_name || name]);
		} else if (kind === 'doctype' || kind === 'list') {
			href = join('/desk/', [slug(name)]);
		} else if (kind === 'form') {
			href = join('/desk/', [slug(item.doctype), item.docname || name]);
		} else if (kind === 'report') {
			href = join('/desk/query-report/', [name]);
		} else if (kind === 'relative_report') {
			href = seg(name) ? '/desk/huf_relative_report?report_id=' + encodeURIComponent(String(name)) : null;
		} else if (kind === 'workspace' || kind === 'desk_page') {
			href = join('/desk/', [slug(name)]);
		} else if (kind === 'dashboard') {
			href = join('/desk/dashboard-view/', [name]);
		} else if (kind === 'builder_page') {
			// The editor path is configurable, so the server's own route wins over the default one.
			href = /^\/[A-Za-z0-9_\-/]+$/.test(item.route || '') && item.route.indexOf('//') !== 0 ? item.route : join('/builder/page/', [item.page_name || name]);
		} else if (kind === 'web_page') {
			var route = typeof item.route === 'string' ? item.route.replace(/^\/+|\/+$/g, '') : '';
			var parts = route ? route.split('/') : [];
			href = parts.length && parts.every(seg) ? '/' + parts.map(seg).join('/') : join('/desk/web-page/', [name]);
		}
		if (!href) return null;
		return { href: href, kind: kind, label: KIND_LABEL[kind] || 'Item', external: false };
	}

	function el(tag, cls, text) {
		var node = document.createElement(tag);
		if (cls) node.className = cls;
		if (text != null) node.textContent = text;
		return node;
	}
	function svg(name) {
		var span = el('span', 'huf-dr-icon');
		span.setAttribute('aria-hidden', 'true');
		span.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">' + (ICONS[name] || ICONS.doc) + '</svg>';
		return span;
	}

	function go(link, event) {
		// Same-tab open inside Desk uses the router so the page does not reload; Studio and others navigate.
		var fr = window.frappe;
		if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
		if (fr && typeof fr.set_route === 'function' && link.getAttribute('href').indexOf('/desk/') === 0) {
			var path = link.getAttribute('href').slice('/desk/'.length);
			if (path.indexOf('?') === -1) {
				event.preventDefault();
				fr.set_route.apply(fr, path.split('/').map(decodeURIComponent));
			}
		}
	}

	function anchor(cls, text, route, newTab) {
		var a = el('a', cls, text);
		a.href = route.href;
		if (newTab) { a.target = '_blank'; a.rel = 'noopener noreferrer'; }
		else a.addEventListener('click', function (event) { go(a, event); });
		return a;
	}

	function stepLine(build) {
		var total = Number(build.total) || 0, done = Math.min(Number(build.done) || 0, total || Infinity);
		var steps = total ? done + ' of ' + total + ' step' + (total === 1 ? '' : 's') : '';
		if (build.status === 'Completed') return total ? 'Built ' + done + ' of ' + total + ' steps' : 'Built';
		if (build.status === 'Failed') return total ? 'Stopped after ' + steps : 'Stopped';
		return total ? 'Building: ' + steps : 'Building';
	}

	function state(build) {
		if (build.status === 'Failed') return 'failed';
		if (build.status === 'Completed') {
			var items = build.artefacts || [];
			return items.some(function (i) { return i.status && i.status !== 'done'; }) ? 'partial' : 'success';
		}
		return 'running';
	}

	function nextStep(build) {
		var raw = String(build.error || '');
		if (/permission|not permitted/i.test(raw)) return 'Ask an administrator to check your access, then try again.';
		if (build.onRetry) return 'Nothing already created is lost. Choose Resume to continue from where it stopped.';
		return 'Nothing already created is lost. Ask DeskAI to continue the build, or open what is ready below.';
	}

	/* A person-readable name: the item's own title, else its slug as words ("roster-40696" -> "Roster"). */
	function humanName(item) {
		var title = typeof item.title === 'string' ? item.title.trim() : '';
		if (title) return title;
		var raw = String(item.name == null ? '' : item.name).trim();
		if (!/^[a-z0-9]+([-_][a-z0-9]+)+$|^[a-z0-9_-]+$/.test(raw) || raw.indexOf(' ') >= 0) return raw;
		var words = raw.split(/[-_]+/).filter(Boolean);
		while (words.length > 1 && /^\d+$/.test(words[words.length - 1])) words.pop();
		return words.map(function (w) { return w.charAt(0).toUpperCase() + w.slice(1); }).join(' ') || raw;
	}

	function primary(rows) {
		var best = null;
		rows.forEach(function (row) {
			var score = PRIORITY[row.item.kind] || 0;
			if (row.ready && (!best || score > best.score)) best = { row: row, score: score };
		});
		return best && best.row;
	}

	function renderCard(host, build) {
		build = build || {};
		var st = state(build);
		var items = Array.isArray(build.artefacts) ? build.artefacts : [];
		var rows = items.map(function (item) {
			var route = routeFor(item);
			return { item: item, route: route, ready: !!route && (!item.status || item.status === 'done') };
		});
		var card = el('section', 'huf-dr-card is-' + st);
		card.setAttribute('role', 'group');
		card.setAttribute('aria-label', (build.title || 'Build') + ' result');
		var head = el('div', 'huf-dr-head');
		head.appendChild(svg(st === 'failed' ? 'fail' : st === 'success' ? 'ok' : (KIND_ICON[(items[0] || {}).kind] || 'app')));
		var titles = el('div', 'huf-dr-titles');
		titles.appendChild(el('div', 'huf-dr-name', build.title || 'Your build'));
		var status = el('div', 'huf-dr-status', stepLine(build));
		status.setAttribute('role', 'status');
		titles.appendChild(status);
		head.appendChild(titles);
		card.appendChild(head);
		if (build.summary) card.appendChild(el('p', 'huf-dr-summary', String(build.summary)));

		if (st === 'failed' || st === 'partial') {
			var warn = el('p', 'huf-dr-note', st === 'failed' ? 'The build stopped part-way. ' + nextStep(build) : 'Some parts were not finished. Open what is ready, or ask DeskAI to finish the rest.');
			warn.setAttribute('role', 'alert');
			card.appendChild(warn);
			if (st === 'failed' && build.onRetry) {
				var retry = el('button', 'huf-dr-btn', 'Resume build');
				retry.type = 'button';
				retry.addEventListener('click', function () { build.onRetry(); });
				card.appendChild(retry);
			}
		}

		var main = primary(rows);
		if (main) {
			var wrap = el('div', 'huf-dr-main');
			var button = anchor('huf-dr-primary', 'Open ' + humanName(main.item), main.route, false);
			wrap.appendChild(button);
			card.appendChild(wrap);
		}

		if (rows.length) {
			var list = el('ul', 'huf-dr-list');
			rows.forEach(function (row) {
				var li = el('li', 'huf-dr-row');
				li.appendChild(svg(KIND_ICON[row.item.kind] || 'doc'));
				var text = el('div', 'huf-dr-text');
				text.appendChild(el('div', 'huf-dr-item', humanName(row.item) || row.item.kind));
				var sub = KIND_LABEL[row.item.kind] || 'Item';
				if (row.item.status && row.item.status !== 'done') sub += ' (not finished)';
				text.appendChild(el('div', 'huf-dr-kind', sub));
				li.appendChild(text);
				var actions = el('div', 'huf-dr-actions');
				if (row.ready) {
					var label = humanName(row.item) || sub;
					// The primary button above already opens this item in the same tab.
					if (!main || main.item !== row.item) {
						var open = anchor('huf-dr-link', 'Open', row.route, false);
						open.setAttribute('aria-label', 'Open ' + label);
						actions.appendChild(open);
					}
					var tab = anchor('huf-dr-link', 'Open in new tab', row.route, true);
					tab.setAttribute('aria-label', 'Open ' + label + ' in new tab');
					actions.appendChild(tab);
				}
				if (row.item.undo && typeof build.onUndo === 'function') {
					var undo = el('button', 'huf-dr-link huf-dr-undo', 'Undo');
					undo.type = 'button';
					undo.setAttribute('aria-label', 'Undo ' + (row.item.name || sub));
					undo.addEventListener('click', function () { build.onUndo(row.item); });
					actions.appendChild(undo);
				}
				li.appendChild(actions);
				list.appendChild(li);
			});
			card.appendChild(list);
		}
		host.replaceChildren(card);
		return card;
	}

	window.hufDeskaiResult = { routeFor: routeFor, renderCard: renderCard, stepLine: stepLine, state: state };
})();
