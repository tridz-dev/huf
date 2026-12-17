/* Huf DeskAI chat history: header buttons (New chat, History) and the recent-chats popover.
 * Plain script, no imports. Exposes window.hufDeskaiHistory. Styles: css/deskai_history.css */
(function () {
	'use strict';
	var KEY_PREFIX = 'huf_deskai_conversation:';
	var ICONS = {
		compose: '<path d="M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.375 2.625a1 1 0 0 1 3 3l-9.013 9.014a2 2 0 0 1-.853.505l-2.873.84a.5.5 0 0 1-.62-.62l.84-2.873a2 2 0 0 1 .506-.852z"/>',
		clock: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
		search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
	};
	var state = null;

	function icon(name) {
		return '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + ICONS[name] + '</svg>';
	}

	function relativeTime(item, now) {
		var then = item && item.timestamp ? item.timestamp * 1000
			: new Date(String(item && item.last_activity || '').replace(' ', 'T')).getTime();
		if (!isFinite(then)) return '';
		var secs = Math.max(0, ((now || Date.now()) - then) / 1000);
		if (secs < 60) return 'Just now';
		if (secs < 3600) return Math.floor(secs / 60) + 'm ago';
		if (secs < 86400) return Math.floor(secs / 3600) + 'h ago';
		if (secs < 86400 * 7) return Math.floor(secs / 86400) + 'd ago';
		return new Date(then).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
	}

	function contextLabel(ctx) {
		if (!ctx) return '';
		if (ctx.doctype && ctx.docname) return ctx.doctype + ' ' + ctx.docname;
		if (ctx.doctype) return ctx.doctype;
		return ctx.route ? String(ctx.route).split('/').slice(0, 2).join(' ') : '';
	}

	function filterItems(items, query) {
		var q = String(query || '').trim().toLowerCase();
		if (!q) return items.slice();
		return items.filter(function (item) {
			return (String(item.title || '') + ' ' + contextLabel(item.context)).toLowerCase().indexOf(q) !== -1;
		});
	}

	function storageKey(user) { return KEY_PREFIX + (user || 'anonymous'); }
	function loadId(user) { try { return localStorage.getItem(storageKey(user)) || null; } catch (e) { return null; } }
	function saveId(user, id) {
		try {
			if (id) localStorage.setItem(storageKey(user), id); else localStorage.removeItem(storageKey(user));
		} catch (e) { /* storage unavailable: history still works for this page view */ }
	}

	function el(tag, cls, text) {
		var n = document.createElement(tag);
		if (cls) n.className = cls;
		if (text) n.textContent = text;
		return n;
	}

	function iconButton(name, label, cls) {
		var b = el('button', 'huf-dh-btn ' + (cls || ''));
		b.type = 'button';
		b.title = label;
		b.setAttribute('aria-label', label);
		b.innerHTML = icon(name);
		return b;
	}

	function renderList(list, items, query, activeId, onPick) {
		list.replaceChildren();
		var shown = filterItems(items, query);
		if (!shown.length) {
			list.appendChild(el('p', 'huf-dh-empty', items.length ? 'No chats match your search.' : 'No earlier chats yet.'));
			return;
		}
		shown.forEach(function (item) {
			var row = el('button', 'huf-dh-item' + (item.name === activeId ? ' is-active' : ''));
			row.type = 'button';
			row.setAttribute('role', 'option');
			row.setAttribute('aria-selected', String(item.name === activeId));
			row.dataset.conversation = item.name;
			row.appendChild(el('span', 'huf-dh-title', item.title || item.name));
			var meta = [relativeTime(item), contextLabel(item.context)].filter(Boolean).join(' · ');
			if (meta) row.appendChild(el('span', 'huf-dh-meta', meta));
			row.addEventListener('click', function () { onPick(item.name); });
			list.appendChild(row);
		});
	}

	/* mount(header, { fetchList, onPick, onNew, activeId }) puts the two buttons into the panel header. */
	function mount(header, opts) {
		destroy();
		var group = el('div', 'huf-dh-actions');
		var newBtn = iconButton('compose', 'New chat', 'huf-dh-new');
		var histBtn = iconButton('clock', 'Chat history', 'huf-dh-open');
		histBtn.setAttribute('aria-haspopup', 'dialog');
		histBtn.setAttribute('aria-expanded', 'false');
		group.append(newBtn, histBtn);
		var anchor = header.querySelector('.huf-deskai-close');
		if (anchor && anchor.parentNode === header) header.insertBefore(group, anchor); else header.appendChild(group);

		var sheet = el('div', 'huf-dh-sheet');
		sheet.hidden = true;
		sheet.setAttribute('role', 'dialog');
		sheet.setAttribute('aria-label', 'Chat history');
		var searchWrap = el('label', 'huf-dh-search');
		searchWrap.innerHTML = icon('search');
		var search = el('input');
		search.type = 'search';
		search.placeholder = 'Search chats';
		search.setAttribute('aria-label', 'Search chats');
		searchWrap.appendChild(search);
		var list = el('div', 'huf-dh-list');
		list.setAttribute('role', 'listbox');
		list.setAttribute('aria-label', 'Recent chats');
		sheet.append(searchWrap, list);
		(header.parentNode || header).appendChild(sheet);

		var items = [];
		var seq = 0;
		function outside(ev) { if (!sheet.contains(ev.target) && !histBtn.contains(ev.target)) close(); }
		function close(focus) {
			if (sheet.hidden) return false;
			sheet.hidden = true;
			histBtn.setAttribute('aria-expanded', 'false');
			histBtn.classList.remove('is-open');
			document.removeEventListener('click', outside, true);
			if (focus) histBtn.focus();
			return true;
		}
		function paint() {
			renderList(list, items, search.value, opts.activeId && opts.activeId(), function (name) {
				close(true);
				opts.onPick(name);
			});
		}
		async function open() {
			sheet.hidden = false;
			histBtn.setAttribute('aria-expanded', 'true');
			histBtn.classList.add('is-open');
			document.addEventListener('click', outside, true);
			search.value = '';
			var mine = (seq += 1);
			list.replaceChildren(el('p', 'huf-dh-empty', 'Loading…'));
			search.focus();
			try {
				var result = await opts.fetchList();
				if (mine !== seq || sheet.hidden) return;
				items = result || [];
				paint();
			} catch (e) {
				if (mine === seq) list.replaceChildren(el('p', 'huf-dh-empty', 'Could not load your chats.'));
			}
		}
		histBtn.addEventListener('click', function () { if (sheet.hidden) open(); else close(); });
		newBtn.addEventListener('click', function () { close(); opts.onNew(); });
		search.addEventListener('input', paint);
		sheet.addEventListener('keydown', function (ev) {
			if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); close(true); }
		});
		state = { group: group, sheet: sheet, close: close, newBtn: newBtn, histBtn: histBtn };
		return state;
	}

	function destroy() {
		if (!state) return;
		state.close();
		[state.group, state.sheet].forEach(function (n) { if (n.parentNode) n.parentNode.removeChild(n); });
		state = null;
	}

	window.hufDeskaiHistory = {
		mount: mount, destroy: destroy, relativeTime: relativeTime, contextLabel: contextLabel,
		filterItems: filterItems, storageKey: storageKey, loadId: loadId, saveId: saveId,
		handleEscape: function () { return !!state && state.close(true); },
	};
})();
