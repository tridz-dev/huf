/* Legacy DeskAI launcher guard. While Huf has taken over, the legacy launcher must never render,
   even if its settings lookup returns null or fails. The server override answers the lookup; this
   guard covers a stale cache and removes any legacy node that still appears. Frappe sets
   frappe.boot and frappe.db after app includes may have run, so both are read lazily. */
(() => {
	'use strict';
	const GUARD = 'huf-deskai-suppress-guard';
	const LEGACY = '.deskai-toggle, .deskai-widget, .deskai-refs-preview';
	const takeover = () => Boolean(window.frappe?.boot?.huf_deskai_takeover);
	function patchLookup() {
		const db = window.frappe?.db;
		if (!db || db.__hufDeskaiGuard || typeof db.get_single_value !== 'function') return;
		const original = db.get_single_value;
		db.get_single_value = function (doctype, field) {
			if (takeover() && doctype === 'DeskAI Settings' && field === 'enabled') return Promise.resolve(0);
			return original.apply(this, arguments);
		};
		db.__hufDeskaiGuard = GUARD;
	}
	function sweep() {
		patchLookup();
		if (takeover()) document.querySelectorAll(LEGACY).forEach((node) => node.remove());
	}
	function observe() {
		sweep();
		// Coalesce bursts of DOM mutations into one sweep per frame, and ignore removals-only batches.
		let queued = false;
		new MutationObserver((records) => {
			if (queued || !records.some((record) => record.addedNodes.length)) return;
			queued = true;
			requestAnimationFrame(() => { queued = false; sweep(); });
		}).observe(document.documentElement, { childList: true, subtree: true });
	}
	patchLookup();
	observe();
})();

/* Native Desk launcher. The server bootstrap is the authority for whether it mounts. */
(() => {
	'use strict';

	const API = 'huf.ai.deskai.runtime_api.bootstrap';
	const ROOT_ID = 'huf-deskai-root';
	const contextId = () => {
		if (window.crypto && typeof window.crypto.randomUUID === 'function') return window.crypto.randomUUID();
		return `desk-${Date.now()}-${Math.random().toString(36).slice(2)}`;
	};

	function currentContext() {
		const boot = window.frappe && window.frappe.boot;
		const user = window.frappe?.session?.user || boot?.user?.name;
		const site = boot && (boot.site_name || boot.sitename || boot.site);
		if (!user || user === 'Guest' || !site || !window.frappe || typeof frappe.get_route !== 'function') return null;

		const route = frappe.get_route() || [];
		let doctype = null;
		let docname = null;
		let modified = null;
		if (route[0] === 'Form' && route.length >= 3) {
			doctype = String(route[1]);
			docname = String(route[2]);
			const form = window.cur_frm;
			if (form && form.doctype === doctype && form.doc && form.doc.name === docname && form.doc.modified) {
				modified = String(form.doc.modified);
			}
			if (!modified) return null;
		}
		return {
			version: 1,
			context_id: contextId(),
			site: String(site),
			user: String(user),
			route: route.map((part) => String(part)).join('/') || window.location.pathname,
			doctype,
			docname,
			modified,
		};
	}

	// A large build runs as a background job: poll its status, offer Resume if it fails.
	// Result card (hufDeskaiResult) for a build or an applied Studio change. Falls back to nothing when
	// the module is missing so the older status text and link keep working.
	function resultCard(build) {
		if (!window.hufDeskaiResult?.renderCard) return null;
		const host = element('div', 'huf-deskai-result-host');
		try { window.hufDeskaiResult.renderCard(host, build); } catch { return null; }
		return host;
	}
	function studioResultItems(outcome) {
		// A Builder outcome names its page id and the editor route the server computed.
		// Once published, the live address matters more than the editor.
		if (typeof outcome?.page === 'string' && safeRoute(outcome.editor_url)) {
			const live = String(outcome.status || '').startsWith('published') ? safeRoute(`/${outcome.route}`) : null;
			return [{ kind: 'builder_page', name: outcome.title || outcome.page, title: outcome.title, page_name: outcome.page, route: live || outcome.editor_url, status: 'done' }];
		}
		// A created Studio draft lists its pages as {name, route}; an edit names app_name and page_name.
		if (typeof outcome?.app === 'string' && Array.isArray(outcome.pages)) {
			return outcome.pages.filter((page) => page && typeof page.name === 'string')
				.map((page) => ({ kind: 'studio_page', name: page.route === '/' ? outcome.app : `${outcome.app} ${page.route}`, app_name: outcome.app, page_name: page.name, status: 'done' }));
		}
		const link = studioPageLink(outcome);
		if (!link) return [];
		return [{ kind: 'studio_page', name: outcome.page_name, app_name: outcome.app_name, page_name: outcome.page_name, status: 'done' }];
	}

	// A large build runs as a background job: poll its status, show the result card when it ends and
	// offer Resume if it fails.
	async function trackBuild(buildId, { status, error, linkSlot, alive, failureMessage }) {
		const api = 'huf.ai.deskai.app_builder.build_runs';
		const resume = async () => {
			error.textContent = '';
			try {
				await call(`${api}.resume_app_build`, { build_id: buildId });
				linkSlot.replaceChildren();
				trackBuild(buildId, { status, error, linkSlot, alive, failureMessage });
			} catch (failure) {
				error.textContent = failureMessage(failure);
			}
		};
		const show = async (state) => {
			if (state.status === 'Completed' || state.status === 'Failed') {
				let result = null;
				try { result = await call('huf.ai.deskai.app_builder.build_result.get_build_result', { build_id: buildId }); } catch { result = null; }
				const card = resultCard({ ...(result || { title: state.title, done: state.done, total: state.total, artefacts: [] }), status: state.status, onRetry: resume });
				if (card) {
					status.textContent = '';
					linkSlot.replaceChildren(card);
					return true;
				}
			}
			if (state.status === 'Completed') {
				status.textContent = 'Forms, lists, reports and workspace created.';
				const anchor = element('a', 'huf-deskai-studio-link', 'Open workspace');
				anchor.href = safeRoute(`/app/${String(state.title || '').toLowerCase().replace(/ /g, '-')}`);
				anchor.target = '_blank';
				anchor.rel = 'noopener';
				linkSlot.replaceChildren(anchor);
				return true;
			}
			if (state.status === 'Failed') {
				status.textContent = '';
				error.textContent = 'The build stopped part-way. Nothing already created is lost.';
				const again = element('button', 'huf-deskai-secondary', 'Resume build');
				again.type = 'button';
				again.addEventListener('click', async () => { again.disabled = true; await resume(); });
				linkSlot.replaceChildren(again);
				return true;
			}
			const running = resultCard({ status: 'Running', title: state.title, done: state.done || 0, total: state.total || 0, artefacts: [] });
			if (running) { status.textContent = ''; linkSlot.replaceChildren(running); }
			else status.textContent = `Building your app… ${state.done || 0} of ${state.total || '?'} steps`;
			return false;
		};
		for (let attempt = 0; attempt < 600 && alive(); attempt += 1) {
			try {
				if (await show(await call(`${api}.get_app_build`, { build_id: buildId }))) return;
			} catch (failure) {
				error.textContent = failureMessage(failure);
				return;
			}
			await new Promise((resolve) => setTimeout(resolve, attempt ? 3000 : 0));
		}
	}

	// "What was built": poll the background render and show thumbnails plus live check notes.
	// Screenshots live beside the review, never in the signed action arguments.
	async function showBuilt(card, slot, approvalId) {
		if (!approvalId) return;
		const section = element('section', 'huf-deskai-review-group huf-deskai-built');
		section.hidden = true;
		slot.after(section);
		for (let i = 0; i < 20; i += 1) {
			await new Promise((resolve) => window.setTimeout(resolve, 3000));
			let data;
			try { data = await call('huf.ai.deskai.quality.render.job.render_result', { approval_id: approvalId }); } catch (e) { return; }
			if (!data || data.status === 'queued') continue;
			if (data.status !== 'done') return;
			section.append(element('h4', '', 'What was built'));
			const row = element('div', 'huf-deskai-built-shots');
			for (const shot of data.screenshots || []) {
				const url = String(shot.url || '');
				if (!url.startsWith('/private/files/') && !url.startsWith('/files/')) continue;
				const link = element('a', '');
				link.href = url; link.target = '_blank'; link.rel = 'noopener';
				const img = document.createElement('img');
				img.src = url; img.alt = `Screenshot at ${Number(shot.width)} pixels wide`; img.loading = 'lazy';
				img.style.cssText = 'max-width:' + (shot.width > 800 ? '240px' : '90px') + ';border:1px solid #ddd;border-radius:4px;margin-right:8px';
				link.append(img); row.append(link);
			}
			section.append(row);
			for (const f of (data.findings || []).slice(0, 6)) {
				section.append(element('p', 'huf-deskai-review-note', `${safeRecordText(f.where)}: ${safeRecordText(f.message)}`));
			}
			section.hidden = false;
			return;
		}
	}

	async function call(method, args) {
		const response = await fetch('/api/method/' + method, {
			method: 'POST',
			headers: {
				Accept: 'application/json',
				'Content-Type': 'application/json',
				'X-Frappe-CSRF-Token': frappe.csrf_token,
			},
			body: JSON.stringify(args),
		});
		const data = await response.json();
		if (!response.ok || data.exc || data.exc_type) {
			const error = new Error('DeskAI request failed');
			error.exceptionType = data.exc_type;
			error.serverMessage = serverMessage(data);
			throw error;
		}
		return data.message;
	}

	// Framework errors that name a Python module or method path are never shown; callers fall back to plain copy.
	const INTERNAL_TEXT = /Failed to get method|No module named|Traceback|\b(?:huf|frappe)(?:\.[a-z_]+){2,}/i;

	function serverMessage(data) {
		try {
			const [first] = JSON.parse(data._server_messages || '[]');
			const text = String(JSON.parse(first).message || '').replace(/<[^>]*>/g, '').trim();
			return INTERNAL_TEXT.test(text) ? '' : text.slice(0, 300);
		} catch {
			return '';
		}
	}

	function sameContext(first, second) {
		return first && second && ['site', 'user', 'route', 'doctype', 'docname', 'modified']
			.every((key) => first[key] === second[key]);
	}

	// Field keys from a template ("heading", "hero_title") read as labels: "Heading", "Hero Title".
	function titleCase(key) {
		return String(key).replace(/[_-]+/g, ' ').trim().replace(/\b\p{L}/gu, (letter) => letter.toUpperCase());
	}

	function element(tag, className, text) {
		const node = document.createElement(tag);
		if (className) node.className = className;
		if (text) node.textContent = text;
		return node;
	}

	// Lucide glyphs (24px grid, 2px round stroke), drawn inline so they follow the text colour.
	const ICONS = {
		'check-circle': '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
		clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
		'alert-triangle': '<path d="m10.3 3.9-8.5 14.7A2 2 0 0 0 3.5 21.6h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
		'mic-off': '<line x1="2" x2="22" y1="2" y2="22"/><path d="M18.89 13.23A7.12 7.12 0 0 0 19 12v-2"/><path d="M5 10v2a7 7 0 0 0 12 5"/><path d="M15 9.34V5a3 3 0 0 0-5.68-1.33"/><path d="M9 9v3a3 3 0 0 0 5.12 2.12"/><line x1="12" x2="12" y1="19" y2="22"/>',
		'wifi-off': '<path d="M12 20h.01"/><path d="M8.5 16.429a5 5 0 0 1 7 0"/><path d="M5 12.859a10 10 0 0 1 5.17-2.69"/><path d="M19 12.859a10 10 0 0 0-2.007-1.523"/><path d="M2 8.82a15 15 0 0 1 4.177-2.643"/><path d="M22 8.82a15 15 0 0 0-11.288-3.764"/><path d="m2 2 20 20"/>',
		'alert-circle': '<circle cx="12" cy="12" r="10"/><line x1="12" x2="12" y1="8" y2="12"/><line x1="12" x2="12.01" y1="16" y2="16"/>',
	};
	function icon(name, size = 16) {
		const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
		svg.setAttribute('viewBox', '0 0 24 24');
		svg.setAttribute('width', String(size));
		svg.setAttribute('height', String(size));
		svg.setAttribute('fill', 'none');
		svg.setAttribute('stroke', 'currentColor');
		svg.setAttribute('stroke-width', '2');
		svg.setAttribute('stroke-linecap', 'round');
		svg.setAttribute('stroke-linejoin', 'round');
		svg.setAttribute('aria-hidden', 'true');
		svg.setAttribute('class', `huf-deskai-icon huf-deskai-icon-${name}`);
		svg.innerHTML = ICONS[name];
		return svg;
	}

	// "5 minutes ago" for the reviewed revision; falls back to "Revision HH:mm" when Desk's helper is absent.
	function revisionLabel(modified) {
		const raw = String(modified ?? '');
		const pretty = window.frappe?.datetime?.prettyDate;
		if (typeof pretty === 'function' && raw) {
			try { const text = pretty(raw); if (text) return `Revision ${text}`; } catch { /* use the clock form */ }
		}
		const match = raw.match(/(\d{2}:\d{2})/);
		return match ? `Revision ${match[1]}` : 'Revision';
	}

	// Per-agent panel branding (settings.agent_display from bootstrap; apps set it with the
	// deskai_agent_display hook). Only known lucide icons are drawn; anything else keeps the Huf mark.
	const AGENT_ICONS = {
		'square-asterisk': '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 8v8"/><path d="m8.5 14 7-4"/><path d="m8.5 10 7 4"/>',
		sparkles: '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/>',
	};

	function agentDisplay(settings) {
		const raw = settings?.agent_display || {};
		const text = (value, fallback) => (typeof value === 'string' && value.trim() ? value.trim() : fallback);
		const title = text(raw.title, 'Huf AI');
		return {
			title,
			name: title === 'Huf AI' ? 'Huf assistant' : title,
			icon: text(raw.icon, '').toLowerCase().replace(/([a-z])([A-Z])/g, '$1-$2').replace(/[\s_]+/g, '-'),
			placeholder: text(raw.placeholder, ''),
			color: /^(?:#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})|(?:rgba?|hsla?)\([0-9.%, /a-z-]{1,60}\)|var\(--[a-z0-9_-]{1,64}\))$/i.test(raw.color || '') ? raw.color : '',
		};
	}

	function agentMark(display) {
		const paths = AGENT_ICONS[display.icon];
		if (!paths) return null;
		const mark = element('span', 'huf-deskai-mark huf-deskai-mark--agent');
		mark.dataset.icon = display.icon;
		mark.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths}</svg>`;
		if (display.color) mark.style.setProperty('--huf-deskai-agent-color', display.color);
		return mark;
	}

	/** What the context chip says: the record (doctype and name) or, off a record, the name of the Desk page. */
	function contextLabel(context) {
		if (context?.doctype && context?.docname) return `${context.doctype} \u00b7 ${context.docname}`;
		const clean = (value) => String(value || '').replace(/\s+/g, ' ').trim().slice(0, 80);
		const heading = clean(document.querySelector('.page-head:not(.hide) .title-text, .page-head .title-text')?.textContent);
		if (heading) return heading;
		const title = clean(document.title).split(/\s+[|\-\u2013]\s+/)[0];
		return title && !/^frappe$/i.test(title) ? title : 'This Desk page';
	}

	function mount(bootstrap, studio, cards = []) {
		const display = agentDisplay(bootstrap.settings);
		if (!bootstrap.settings.enabled || document.getElementById(ROOT_ID)) return;
		const { launcher_position: launcherPosition, launcher_style: launcherStyle } = bootstrap.settings;
		const position = {
			'Bottom Left': 'left',
			'Right Middle': 'right middle',
			'Top Right': 'right top',
		}[launcherPosition] ?? 'right';
		const onList = String(bootstrap.context.route || '').startsWith('List/');
		const root = element('div', `huf-deskai ${position}${onList ? ' compact' : ''}`);
		root.id = ROOT_ID;
		const launcher = element('button', 'huf-deskai-launcher', launcherStyle === 'Icon + Label' ? display.name : '');
		launcher.type = 'button';
		if (launcherStyle === 'Icon + Label') launcher.classList.add('huf-deskai-launcher--label');
		else launcher.dataset.tip = 'Ask Huf';
		launcher.setAttribute('aria-expanded', 'false');
		launcher.setAttribute('aria-controls', 'huf-deskai-panel');
		launcher.setAttribute('aria-label', `Open ${display.name}`);
		const mark = agentMark(display) || window.hufDeskaiLauncher?.mark?.() || element('span', 'huf-deskai-mark', 'H');
		mark.setAttribute('aria-hidden', 'true');
		chat.launcher = launcher;
		launcher.append(mark);

		const panel = element('section', 'huf-deskai-panel');
		panel.id = 'huf-deskai-panel';
		panel.setAttribute('aria-label', display.name);
		panel.setAttribute('aria-modal', 'false');
		panel.hidden = true;
		const header = element('header', 'huf-deskai-header');
		const titleBlock = element('div', 'huf-deskai-title-block');
		const avatar = agentMark(display);
		if (avatar) { avatar.classList.add('huf-deskai-avatar'); titleBlock.append(avatar); }
		titleBlock.append(element('h2', '', display.title));
		if (display.icon) root.dataset.agentIcon = display.icon;
		const close = element('button', 'huf-deskai-close', '');
		close.type = 'button';
		close.title = 'Close';
		close.setAttribute('aria-label', 'Close');
		close.innerHTML = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
		header.append(titleBlock, close);

		const context = element('div', 'huf-deskai-context');
		const record = contextLabel(bootstrap.context);
		const contextIcon = element('span', 'huf-deskai-context-label', '');
		contextIcon.setAttribute('aria-hidden', 'true');
		contextIcon.innerHTML = '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/></svg>';
		const contextText = element('span', 'huf-deskai-context-text', record);
		context.append(contextIcon, contextText);
		// The chip names where the person is now: refresh when the panel opens and when Desk changes page.
		const refreshContext = () => { contextText.textContent = contextLabel(currentContext() || bootstrap.context); };
		window.frappe?.router?.on?.('change', refreshContext);
		const body = element('div', 'huf-deskai-body');
		// No assistant for this page: no default agent is set and no app resolver claimed the route.
		// Say so plainly (the panel stays useful for Studio or action cards) and point an
		// administrator at the setting instead of promising that messaging will open later.
		const status = element('div', 'huf-deskai-status', 'No assistant is set up for this page.');
		status.setAttribute('role', 'status');
		if (window.frappe?.user?.has_role?.('System Manager')) {
			const setup = element('a', 'huf-deskai-status-link', 'Choose a default assistant');
			setup.href = '/app/huf-deskai-settings';
			status.append(' ', setup);
		}
		body.append(status);
		const composer = element('form', 'huf-deskai-composer');
		const input = element('textarea', '', '');
		input.setAttribute('aria-label', `Message the ${display.name}`);
		input.placeholder = 'No assistant for this page';
		input.disabled = true;
		const send = element('button', 'huf-deskai-send', 'Send');
		send.type = 'button';
		send.disabled = true;
		composer.append(input, send);
		panel.append(header, context, body);
		if (studio || cards.length) {
			body.replaceChildren();
			// One context area at the top of the panel; a proposal in the conversation hides it so the
			// same page is never summarised twice.
			const contextCards = element('div', 'huf-deskai-context-cards');
			contextCards.dataset.deskaiContext = '';
			body.append(contextCards);
			if (studio?.text !== undefined) mountStudioReview(contextCards, bootstrap.context, studio);
			if (studio?.publish) mountStudioPublish(contextCards, bootstrap.context, studio);
			if (cards.length) {
				const suggested = element('details', 'huf-deskai-suggested');
				suggested.append(element('summary', '', 'Suggested actions'));
				cards.forEach((card) => mountActionCard(suggested, bootstrap.context, card));
				contextCards.append(suggested);
			}
		} else if (!bootstrap.settings.default_agent) panel.append(composer);
		if (bootstrap.settings.default_agent) {
			if (!studio && !cards.length) body.replaceChildren();
			panel.append(chatAttach(body, bootstrap));
			mountHistory(header);
		}
		voiceAttach(body, bootstrap);
		root.append(launcher, panel);
		document.body.append(root);
		document.body.classList.add('huf-deskai-active');

		function setOpen(open, focus = true) {
			panel.hidden = !open;
			launcher.setAttribute('aria-expanded', String(open));
			root.classList.toggle('open', open);
			if (open) refreshContext();
			if (!open) window.hufDeskaiPicker?.disarm?.();
			if (!focus) return;
			if (open) close.focus();
			else launcher.focus();
		}
		launcher.addEventListener('click', () => setOpen(panel.hidden));
		window.hufDeskaiLayout?.init?.(root, panel, { headerEl: header });
		if (bootstrap.settings.enabled) window.hufDeskaiDialogs?.start?.();
		else window.hufDeskaiDialogs?.stop?.();
		chat.layout = window.hufDeskaiLayout;
		// Frappe's own "not permitted" / error page replaces the view; the assistant has nothing to act on there.
		const watchErrors = setInterval(() => {
			if (!root.isConnected) { clearInterval(watchErrors); return; }
			const blocked = [...document.querySelectorAll('.message-page, .page-error')]
				.some((node) => !node.closest('[style*="display: none"], [hidden]'))
				|| [...document.querySelectorAll('.modal.show .modal-title, .msgprint')]
					.some((node) => /not permitted/i.test(node.textContent || ''));
			root.hidden = blocked;
			if (blocked && !panel.hidden) setOpen(false, false);
		}, 600);
		// Shrink to an icon while any Desk list/report scrolls so rows are never covered; restore when idle.
		let idle;
		document.addEventListener('scroll', (event) => {
			if (root.contains(event.target)) return;
			root.classList.add('scrolling');
			clearTimeout(idle);
			idle = setTimeout(() => root.classList.remove('scrolling'), 900);
		}, { capture: true, passive: true });
		close.addEventListener('click', () => setOpen(false));
		composer.addEventListener('submit', (event) => event.preventDefault());
		panel.addEventListener('keydown', (event) => {
			if (event.key !== 'Escape') return;
			// Innermost first: picker, mode menu, focus layout, then the panel itself. Whichever step
			// consumes the key stops it, so Frappe's own Escape handlers do not also act on it.
			if (window.hufDeskaiPicker?.handleEscape?.()
				|| chat.closeModeMenu?.()
				|| window.hufDeskaiHistory?.handleEscape?.()
				|| window.hufDeskaiLayout?.handleEscape?.()) {
				event.stopPropagation();
				return;
			}
			event.stopPropagation();
			setOpen(false);
		});
		return setOpen;
	}

	const STUDIO_API = 'huf.ai.deskai.studio_action_api';
	const STUDIO_API_PUBLISH = 'huf.ai.deskai.studio_publish_api';
	const STUDIO_ACTION = 'studio_draft_text';
	const PUBLISH_ACTION = 'studio_publish_page';
	const RESTORE_ACTION = 'studio_restore_page';
	const DRAFT_UNDO_ACTION = 'studio_draft_undo';
	const DRAFT_UNDO_METHOD = 'huf.ai.deskai.restore.draft_undo.confirm_draft_undo';
	const STUDIO_API_RESTORE = 'huf.ai.deskai.restore.studio_restore_api';
	let requestedContext;
	const cardControllers = new Map();

	async function start(force = false) {
		const context = currentContext();
		if (force !== true && sameContext(context, requestedContext)) return;
		if (chat.busy && chat.turnContext
			&& (chat.turnContext.route !== (frappe.get_route?.() || []).map(String).join('/')
				|| (chat.turnContext.context && !sameContext(chat.turnContext.context, context)))) {
			chat.token += 1;
			chat.busy = false;
			chat.turnContext = null;
			chat.view?.sync();
			chat.log?.querySelectorAll('.huf-deskai-working, .huf-deskai-chat-resume').forEach((node) => {
				if (node.classList.contains('huf-deskai-working')) stopWorking(node);
				else node.remove();
			});
		}
		const previous = document.getElementById(ROOT_ID);
		const stayOpen = previous?.querySelector('[aria-expanded="true"]')
			&& (requestedContext?.route === context?.route || chat.conversationId);
		const restoreFocus = previous?.contains(document.activeElement);
		previous?.remove();
		// The picker never survives a remount: it is disarmed, and picks from another route are dropped.
		window.hufDeskaiPicker?.disarm?.();
		if (requestedContext?.route !== context?.route) window.hufDeskaiPicker?.clear?.();
		chat.unsubPicker?.();
		chat.unsubPicker = null;
		requestedContext = context;
		let mounted = false;
		try {
			if (!context) return;
			const response = await call(API, { context });
			if (!response || response.available === false) return;
			if (response?.settings?.version !== 1 || response.context?.context_id !== context.context_id) return;
			const studio = response.settings.enabled ? await studioTarget(response) : null;
			const cards = response.settings.enabled ? actionCardsFor(response) : [];
			if (requestedContext !== context || !sameContext(context, currentContext())) return;
			const setOpen = mount(response, studio, cards);
			mounted = true;
			if (stayOpen) setOpen?.(true, restoreFocus);
		} catch {
			console.debug('DeskAI bootstrap unavailable; launcher not mounted.');
		} finally {
			// No remount followed: release the docked margin and stop watching dialogs. A newer start()
			// owns the layout when it has superseded this one.
			if (!mounted && requestedContext === context) {
				window.hufDeskaiLayout?.destroy?.();
				window.hufDeskaiDialogs?.stop?.();
			}
		}
	}

	async function studioTarget({ context, settings }) {
		const canEdit = settings.allowed_actions?.includes(STUDIO_ACTION);
		const canPublish = settings.allowed_actions?.includes(PUBLISH_ACTION);
		if (context.doctype !== 'Studio Page' || !(canEdit || canPublish)
			|| !sameContext(context, currentContext())) return null;
		const form = window.cur_frm;
		const doc = form.doc;
		if (doc.is_standard || !doc.studio_app || !form.has_perm('write')) return null;
		const heading = canEdit ? findStudioHeading(doc.draft_blocks || doc.blocks) : null;
		const publish = canPublish && hasBlocks(doc.draft_blocks)
			? { title: doc.page_title || doc.name, pageRoute: doc.route, guests: !!doc.allow_guest } : null;
		if (!heading && !publish) return null;
		try {
			const [access, app] = await Promise.all([
				call('frappe.client.get_doc_permissions', { doctype: 'Studio App', docname: doc.studio_app }),
				call('frappe.client.get_value', {
					doctype: 'Studio App', filters: { name: doc.studio_app }, fieldname: ['route', 'is_standard'],
				}),
			]);
			if (!access?.permissions?.read || !access.permissions.write || app?.is_standard !== 0) return null;
			const canRestore = !!publish && settings.allowed_actions?.includes(RESTORE_ACTION);
			return { ...heading, publish, canRestore, appName: doc.studio_app, link: studioLink(doc, app) };
		} catch {
			return null;
		}
	}

	function findStudioHeading(value) {
		let tree;
		try {
			tree = typeof value === 'string' ? JSON.parse(value) : value;
		} catch {
			return null;
		}
		const counts = new Map();
		const headings = [];
		function visit(blocks, sectionId) {
			if (!Array.isArray(blocks)) return;
			for (const block of blocks) {
				if (!block || typeof block !== 'object') continue;
				const { componentId, componentName, originalElement, componentProps, children } = block;
				const hasId = typeof componentId === 'string' && componentId.trim();
				if (hasId) counts.set(componentId, (counts.get(componentId) ?? 0) + 1);
				if (hasId && sectionId && componentName === 'TextBlock' && /^h[1-6]$/.test(componentProps?.tag)
					&& typeof componentProps?.text === 'string' && plainText(componentProps.text)) {
					headings.push({ sectionId, blockId: componentId, text: componentProps.text });
				}
				const isSection = hasId && originalElement === 'div' && ['container', 'div'].includes(componentName);
				visit(children, isSection ? componentId : sectionId);
			}
		}
		visit(tree, null);
		return headings.find(({ sectionId, blockId }) => counts.get(sectionId) === 1 && counts.get(blockId) === 1);
	}

	function hasBlocks(value) {
		try {
			const tree = typeof value === 'string' ? JSON.parse(value) : value;
			return Array.isArray(tree) && tree.length > 0;
		} catch {
			return false;
		}
	}

	function plainText(text) {
		return !/<\s*\/?\s*[a-zA-Z][^>]*>|javascript\s*:|<script|\bon\w+\s*=|\{\{.*?\}\}/i.test(text);
	}

	function studioLink(doc, app) {
		const validSegment = (part) => /^[\p{L}\p{N}_~-][\p{L}\p{N}._~-]*$/u.test(part);
		const parts = typeof doc.route === 'string' && doc.route.startsWith('/')
			? doc.route.slice(1).replace(/\/$/, '').split('/') : null;
		if (app.route && validSegment(app.route) && parts && (parts[0] === '' && parts.length === 1 || parts.every(validSegment))) {
			const route = [app.route, ...parts].map(encodeURIComponent).join('/');
			return { href: '/dev/' + route, label: 'Open Studio preview' };
		}
		const ids = [doc.studio_app, doc.name];
		if (ids.some((id) => id === '.' || id === '..')) return null;
		return { href: '/studio/app/' + ids.map(encodeURIComponent).join('/'), label: 'Open Studio editor' };
	}

	function mountStudioReview(body, context, studio) {
		const label = element('label', '', 'New heading');
		const input = element('textarea', 'huf-deskai-draft-input');
		input.rows = 2;
		input.maxLength = 2000;
		label.htmlFor = input.id = 'huf-deskai-heading';
		input.value = studio.text;
		const review = actionButton('Review draft');
		const accept = actionButton('Accept draft');
		const edit = actionButton('Keep editing');
		const refresh = actionButton('Reload Studio Page');
		const actions = element('div', 'huf-deskai-draft-actions');
		const status = element('p', 'huf-deskai-status', 'Edit the heading to review a Studio draft.');
		status.setAttribute('role', 'status');
		const diff = element('dl', 'huf-deskai-diff');
		const after = element('dd');
		const afterLabel = element('dt', '', 'After');
		diff.append(element('dt', '', 'Before'), element('dd', '', studio.text), afterLabel, after);
		actions.append(review, accept, edit, refresh);
		const target = element('p', 'huf-deskai-draft-target', `${studio.appName} · ${revisionLabel(context.modified)}`);
		body.append(element('h3', '', 'Studio draft'), target, diff, label, input, actions, status);
		if (studio.link) {
			const link = element('a', 'huf-deskai-studio-link', studio.link.label);
			link.href = studio.link.href;
			link.target = '_blank';
			link.rel = 'noopener';
			body.append(link);
		}

		let proposal;
		let pending = false;
		let state = 'editing';

		function sync() {
			const text = input.value;
			review.hidden = state !== 'editing';
			review.disabled = pending || !text.trim() || text === studio.text || text.length > 2000 || !plainText(text);
			label.hidden = input.hidden = state !== 'editing';
			input.disabled = pending;
			accept.hidden = state !== 'review';
			accept.disabled = edit.disabled = pending;
			edit.hidden = accept.hidden;
			refresh.hidden = state !== 'stale' && state !== 'saved';
			refresh.disabled = pending;
			after.hidden = afterLabel.hidden = !proposal;
		}

		function requireCurrent() {
			if (body.isConnected && sameContext(context, currentContext()) && !window.cur_frm.is_dirty()) return true;
			state = 'stale';
			status.textContent = 'The page has changed. Save any form edits and reload the page before reviewing again.';
			sync();
			focusVisible(refresh);
			return false;
		}

				input.addEventListener('input', () => {
			sync();
			status.textContent = input.value && !plainText(input.value)
				? 'Enter a plain-text heading.'
				: 'Edit the heading to review a Studio draft.';
		});
		review.addEventListener('click', async () => {
			if (review.disabled || !requireCurrent()) return;
			const text = input.value;
			const payload = {
				version: 1,
				context,
				action: {
					version: 1,
					kind: STUDIO_ACTION,
					target: { doctype: context.doctype, docname: context.docname },
					context_id: context.context_id,
					expected_revision: context.modified,
					idempotency_key: contextId(),
					args: { app_name: studio.appName, section_id: studio.sectionId, text_block_id: studio.blockId, text },
				},
			};
			pending = true;
			status.textContent = 'Preparing draft review…';
			sync();
			try {
				const result = await call(STUDIO_API + '.propose_studio_draft', { payload });
				if (!requireCurrent()) return;
				if (result?.version !== 1 || !result.approval_id || result.before_text !== studio.text
					|| result.after_text !== text) throw new Error('Unexpected Studio draft proposal');
				proposal = { ...payload, approval_id: result.approval_id };
				after.textContent = result.after_text;
				state = 'review';
				status.textContent = 'Review the changes before accepting this draft.';
			} catch (error) {
				if (error.exceptionType === 'TimestampMismatchError') {
					state = 'stale';
					status.textContent = 'This review is out of date. Reload the Studio Page to try again.';
				} else {
					status.textContent = 'The draft could not be reviewed. Check your heading and page access, then try again.';
				}
			} finally {
				pending = false;
				sync();
				focusVisible(state === 'review' ? accept : state === 'stale' ? refresh : input);
			}
		});
		edit.addEventListener('click', () => {
			if (edit.disabled || state !== 'review' || !requireCurrent()) return;
			proposal = undefined;
			state = 'editing';
			status.textContent = 'Edit the heading to review a Studio draft.';
			sync();
			input.focus();
		});
		accept.addEventListener('click', async () => {
			if (accept.disabled || state !== 'review' || !requireCurrent()) return;
			pending = true;
			status.textContent = 'Saving Studio draft…';
			sync();
			try {
				const result = await call(STUDIO_API + '.confirm_studio_draft', { payload: proposal });
				if (result?.version !== 1 || !result.draft_only || result.page_name !== context.docname
					|| result.app_name !== studio.appName) throw new Error('Unexpected Studio draft confirmation');
				state = 'saved';
				status.textContent = 'Draft saved. You can open Studio to see the updated heading.';
			} catch {
				state = 'stale';
				status.textContent = 'The draft could not be confirmed. Reload the Studio Page to check its current state.';
			} finally {
				pending = false;
				sync();
				focusVisible(refresh);
			}
		});
		refresh.addEventListener('click', async () => {
			const form = window.cur_frm;
			if (form?.doctype !== context.doctype || form.doc?.name !== context.docname) return;
			if (form.is_dirty()) {
				status.textContent = 'Save your form edits before reloading the Studio Page.';
				return;
			}
			pending = true;
			sync();
			try {
				await form.reload_doc();
				if (body.isConnected) await start(true);
			} catch {
				status.textContent = 'The Studio Page could not be reloaded. Try again.';
			} finally {
				pending = false;
				sync();
			}
		});
		sync();
	}

	// Publishing is its own review and approval; applying a draft never reaches it.
	function mountStudioPublish(body, initialContext, studio) {
		let context = initialContext;
		const { title } = studio.publish;
		const section = element('section', 'huf-deskai-publish');
		const heading = element('h3', '', 'Publish page');
		const target = element('p', 'huf-deskai-draft-target', `${studio.appName} · ${revisionLabel(context.modified)}`);
		const reviewNote = element('p', 'huf-deskai-review-note');
		reviewNote.hidden = true;
		const details = element('dl', 'huf-deskai-diff');
		details.hidden = true;
		const review = actionButton(`Review publish of ${title}`);
		const confirm = actionButton(`Publish ${title}`);
		const cancel = actionButton('Cancel');
		const actions = element('div', 'huf-deskai-draft-actions huf-deskai-publish-actions');
		const error = element('p', 'huf-deskai-publish-error');
		error.setAttribute('role', 'alert');
		const status = element('p', 'huf-deskai-status', 'Publishing makes the saved draft live for its viewers.');
		status.setAttribute('role', 'status');
		actions.append(review, confirm, cancel, error);
		section.append(heading, target, reviewNote, details, actions, status);
		body.append(section);

		let proposal;
		let pending = false;
		let kept = false;
		let stale = false;
		function sync() {
			review.hidden = !!proposal;
			review.textContent = kept ? 'Review again' : `Review publish of ${title}`;
			confirm.hidden = cancel.hidden = !proposal;
			details.hidden = !proposal && !kept;
			reviewNote.hidden = !kept;
			status.hidden = !status.textContent;
			review.disabled = confirm.disabled = cancel.disabled = pending;
			error.hidden = !error.textContent;
		}
		function current() {
			if (body.isConnected && sameContext(context, currentContext()) && !window.cur_frm.is_dirty()) return true;
			error.textContent = 'This page changed. Save form edits and reload the Studio Page, then review again.';
			status.textContent = '';
			proposal = undefined;
			sync();
			return false;
		}
		function describe(result) {
			details.replaceChildren(
				element('dt', '', 'Destination'), element('dd', '', `/${result.app_route}${result.page_route}`),
				element('dt', '', 'Visible to'), element('dd', '', result.allow_guest ? 'Anyone, including guests' : 'Signed-in users with access'),
				element('dt', '', 'Reviewed revision'), element('dd', '', result.reviewed_revision),
			);
		}
		function payloadFor() {
			return {
				version: 1,
				context,
				action: {
					version: 1,
					kind: PUBLISH_ACTION,
					target: { doctype: context.doctype, docname: context.docname },
					context_id: context.context_id,
					expected_revision: context.modified,
					idempotency_key: contextId(),
					args: { app_name: studio.appName },
				},
			};
		}
		review.addEventListener('click', async () => {
			if (pending) return;
			if (stale) {
				try { await window.cur_frm.reload_doc?.(); } catch { /* current() below reports a changed form */ }
				const fresh = currentContext();
				if (fresh) {
					context = fresh;
					target.textContent = `${studio.appName} · ${revisionLabel(context.modified)}`;
				}
			}
			if (!current()) return;
			const payload = payloadFor();
			pending = true;
			error.textContent = '';
			status.textContent = 'Preparing publish review…';
			sync();
			try {
				const result = await call(STUDIO_API_PUBLISH + '.propose_studio_publish', { payload });
				if (!current()) return;
				if (result?.version !== 1 || !result.approval_id || result.page_name !== context.docname
					|| result.reviewed_revision !== context.modified) throw new Error('Unexpected publish proposal');
				kept = stale = false;
				proposal = { ...payload, approval_id: result.approval_id };
				describe(result);
				status.textContent = 'Check the destination, then publish.';
			} catch (failure) {
				error.textContent = failure.exceptionType === 'TimestampMismatchError'
					? 'This review is out of date. Reload the Studio Page to try again.'
					: failure.serverMessage || 'The publish could not be reviewed. Check your access and try again.';
				status.textContent = '';
			} finally {
				pending = false;
				sync();
				focusVisible(proposal ? confirm : review);
			}
		});
		cancel.addEventListener('click', () => {
			if (pending) return;
			proposal = undefined;
			kept = stale = false;
			error.textContent = '';
			status.textContent = 'Publishing makes the saved draft live for its viewers.';
			sync();
			review.focus();
		});
		confirm.addEventListener('click', async () => {
			if (pending || !proposal || !current()) return;
			pending = true;
			error.textContent = '';
			status.textContent = `Publishing ${title} and checking the live page…`;
			sync();
			try {
				const result = await call(STUDIO_API_PUBLISH + '.confirm_studio_publish', { payload: proposal });
				const unverified = result?.status === 'published_unverified';
				if (result?.version !== 1 || result.page_name !== context.docname
					|| (!unverified && (result.status !== 'published_verified' || !result.served?.served_sha256))) {
					throw new Error('Unexpected publish confirmation');
				}
				status.textContent = unverified
					? `${title} is published but NOT verified. ${result.verification_error || ''} ${result.remediation || ''}`
					: `${title} is published and verified live at ${result.served.route}.`;
				proposal = undefined;
				kept = false;
				confirm.hidden = true;
				if (unverified) mountStudioRestore(body, studio, result, section);
			} catch (failure) {
				stale = failure.exceptionType === 'TimestampMismatchError';
				kept = true;
				proposal = undefined;
				reviewNote.textContent = stale
					? `Not published. Reviewed at revision ${context.modified}, which is no longer current.`
					: `Not published. Reviewed at revision ${context.modified}.`;
				status.textContent = '';
				error.textContent = stale
					? 'This page changed after your review. Use Review again to check the latest revision.'
					: failure.serverMessage
						|| 'The publish could not be confirmed. Reload the Studio Page to check its current state.';
			} finally {
				pending = false;
				sync();
				focusVisible(review);
				if (kept) revealCard(section);
			}
		});
		sync();
	}

	// Restoring the revision served before an unverified publish is its own review and approval.
	function mountStudioRestore(body, studio, published, after) {
		const available = published.restore?.available === true;
		const section = element('section', 'huf-deskai-publish');
		const note = element('p', 'huf-deskai-status', !available
			? `Nothing to restore: ${published.restore?.reason || 'no previous revision was kept'}.`
			: studio.canRestore
				? 'Restoring republishes the revision that was live before this publish, after its own review.'
				: 'Restoring the previous revision needs the Studio restore permission in DeskAI settings.');
		const details = element('dl', 'huf-deskai-diff');
		const review = actionButton('Restore previous revision');
		const confirm = actionButton('Confirm restore');
		const cancel = actionButton('Cancel');
		const error = element('p', 'huf-deskai-publish-error');
		error.setAttribute('role', 'alert');
		const status = element('p', 'huf-deskai-status');
		status.setAttribute('role', 'status');
		const actions = element('div', 'huf-deskai-draft-actions huf-deskai-publish-actions');
		actions.append(review, confirm, cancel);
		section.append(element('h3', '', 'Restore previous revision'), note, details, actions, error, status);
		review.hidden = !(available && studio.canRestore);
		confirm.hidden = cancel.hidden = details.hidden = error.hidden = status.hidden = true;
		after.after(section);
		let proposal;
		let busy = false;
		let done = false;
		const show = (reviewing) => {
			review.hidden = reviewing || done || !(available && studio.canRestore); confirm.hidden = cancel.hidden = details.hidden = !reviewing;
			review.disabled = confirm.disabled = cancel.disabled = busy;
			error.hidden = !error.textContent; status.hidden = !status.textContent;
		};
		review.addEventListener('click', async () => {
			if (busy) return;
			busy = true; error.textContent = ''; status.textContent = 'Preparing restore review…'; show(false);
			try {
				// The open form still shows the pre-publish revision; the server checks the stored one.
				const open = currentContext();
				if (!open || open.docname !== published.page_name) {
					throw Object.assign(new Error('changed'), { serverMessage: 'Open the Studio Page this publish belongs to to restore it.' });
				}
				const context = { ...open, modified: published.stored_revision };
				const payload = { version: 1, context, action: { version: 1, kind: RESTORE_ACTION,
					target: { doctype: context.doctype, docname: context.docname }, context_id: context.context_id,
					expected_revision: context.modified, idempotency_key: contextId(),
					args: { app_name: studio.appName, source_approval_id: published.restore.source_approval_id } } };
				const result = await call(STUDIO_API_RESTORE + '.propose_studio_restore', { payload });
				if (result?.version !== 1 || !result.approval_id || result.reviewed_revision !== context.modified) throw new Error('Unexpected restore proposal');
				proposal = { ...payload, approval_id: result.approval_id };
				details.replaceChildren(
					element('dt', '', 'Destination'), element('dd', '', `/${result.app_route}${result.page_route}`),
					element('dt', '', 'Visible to'), element('dd', '', result.allow_guest ? 'Anyone, including guests' : 'Signed-in users with access'),
					element('dt', '', 'Restores'), element('dd', '', `Previous revision ${result.restore_sha256.slice(0, 12)}`),
					element('dt', '', 'Replaces'), element('dd', '', `Current revision ${result.reviewed_revision}`));
				status.textContent = 'Check the destination, then restore.';
			} catch (failure) {
				proposal = undefined;
				error.textContent = failure.serverMessage || 'The restore could not be reviewed. Check your access and try again.';
				status.textContent = '';
			} finally { busy = false; show(!!proposal); focusVisible(proposal ? confirm : review); revealCard(section); }
		});
		cancel.addEventListener('click', () => {
			if (busy) return;
			proposal = undefined; error.textContent = ''; status.textContent = ''; show(false); review.focus();
		});
		confirm.addEventListener('click', async () => {
			if (busy || !proposal) return;
			busy = true; error.textContent = ''; status.textContent = 'Restoring and checking the live page…'; show(true);
			try {
				const result = await call(STUDIO_API_RESTORE + '.confirm_studio_restore', { payload: proposal });
				const unverified = result?.status === 'restored_unverified';
				if (result?.version !== 1 || (!unverified && (result.status !== 'restored_verified' || !result.served?.served_sha256))) throw new Error('Unexpected restore confirmation');
				status.textContent = unverified
					? `Previous revision restored but NOT verified. ${result.verification_error || ''} ${result.remediation || ''}`
					: `Previous revision restored and verified live at ${result.served.route}.`;
				proposal = undefined; done = true; show(false);
				// Keep this card: the form's own refresh must not rebuild the panel over the result.
				requestedContext = { ...requestedContext, modified: result.stored_revision };
				try { await window.cur_frm?.reload_doc?.(); } catch { /* the form reports its own state */ }
			} catch (failure) {
				proposal = undefined;
				error.textContent = failure.exceptionType === 'TimestampMismatchError'
					? 'This page changed after your review. The previous revision was not restored.'
					: failure.serverMessage || 'The restore could not be confirmed. Reload the Studio Page to check its current state.';
				status.textContent = '';
				show(false);
			} finally { busy = false; show(false); if (!done) focusVisible(review); revealCard(section); }
		});
	}

	// ---- Typed review cards for the site-changing handlers -------------------------------
	// One generic propose -> review -> confirm card. Each spec supplies its endpoints, inputs,
	// the typed review fields it renders, and action-specific labels. Nothing is written until
	// the explicit confirm control is used, and every failure shows beside the action buttons.

	const PAGE_API = 'huf.ai.deskai.page_action_api';
	const WEBPAGE_API = 'huf.ai.deskai.webpage_action_api';
	const REPORT_API = 'huf.ai.deskai.report_action_api';
	const PLAIN_FIELD_TYPES = ['Data', 'Small Text', 'Text', 'Markdown Editor', 'Link', 'Select', 'Int', 'Check', 'Attach Image'];

	// Server reason codes (check_desk_page_eligibility) shown as plain denied states.
	const DENIED_COPY = {
		developer_mode_off: 'Desk pages can only be registered while developer mode is on for this site.',
		administrator_required: 'Only the Administrator account can register Desk pages.',
		page_create_denied: 'Your role cannot create this kind of page.',
		module_unknown: 'This module no longer exists. Reload the form.',
		module_app_missing: 'The app that owns this module is not installed.',
		module_blocked: 'This module is blocked for your account.',
	};

	const splitList = (text) => String(text || '').split(',').map((part) => part.trim()).filter(Boolean);

	function safeRoute(path) {
		return typeof path === 'string' && /^\/[A-Za-z0-9_\-/]*$/.test(path) ? path : null;
	}

	function deskPageCard(form) {
		if (form.doctype !== 'Module Def') return null;
		return {
			kind: 'desk_page_register', api: PAGE_API, propose: 'propose_desk_page', confirm: 'confirm_desk_page',
			heading: 'Register Desk page',
			hint: 'Exposes an installed Frappe UI island as a Desk page for the roles you list. No files are written.',
			reviewLabel: 'Review Desk page',
			confirmLabel: () => 'Register Desk page',
			fields: [
				{ name: 'page_name', label: 'Page name', required: true, placeholder: 'claim-queue', help: '3 to 20 lowercase letters, digits or hyphens.' },
				{ name: 'title', label: 'Title', required: true, placeholder: 'Claim queue' },
				{ name: 'island', label: 'Island', required: true, placeholder: 'claims.queue' },
				{ name: 'roles', label: 'Roles', required: true, placeholder: 'System Manager', help: 'Separate roles with commas. Guest and All are not allowed.' },
			],
			prefill: (args) => ({
				page_name: args.page_name, title: args.title, island: args.island, roles: (args.roles || []).join(', '),
			}),
			args: (values, context) => ({
				module: context.docname, page_name: values.page_name.trim(), title: values.title.trim(),
				island: values.island.trim(), roles: splitList(values.roles),
			}),
			preflight: async (context) => {
				const result = await call(PAGE_API + '.check_desk_page_eligibility', { module: context.docname });
				return (result?.denied || []).map((item) => DENIED_COPY[item.code] || String(item.message || ''));
			},
			check: (result, context, args) => result.module === context.docname
				&& result.module_revision === context.modified && result.page_name === args.page_name
				&& Array.isArray(result.roles),
			describe: (result) => [
				['Route', result.route], ['Module', result.module], ['Island', result.island],
				['Visible to roles', result.roles.join(', ')], ['Reviewed revision', result.module_revision],
			],
			confirmed: (result) => result.status === 'registered_verified' && result.verified?.route === result.route,
			success: (result) => `Desk page registered and verified at ${result.route}.`,
			link: (result) => ({ href: safeRoute(result.route), label: 'Open the new Desk page' }),
		};
	}

	function webPageCard(form) {
		if (form.doctype !== 'Web Template') return null;
		const declared = (form.doc.fields || []).filter((field) => PLAIN_FIELD_TYPES.includes(field.fieldtype)
			&& /^[A-Za-z_][A-Za-z0-9_]*$/.test(field.fieldname || ''));
		return {
			kind: 'web_page_create', api: WEBPAGE_API, propose: 'propose_web_page_create', confirm: 'confirm_web_page_create',
			heading: 'Create Web Page',
			hint: 'Fills this template with plain text values. Scripts, styles and HTML are never accepted.',
			reviewLabel: 'Review Web Page',
			confirmLabel: (result) => (result.published ? 'Create and publish Web Page' : 'Create unpublished Web Page'),
			fields: [
				{ name: 'title', label: 'Page title', required: true, placeholder: 'Fire safety' },
				{ name: 'route', label: 'Route', required: true, placeholder: 'fire-safety', help: 'Lowercase letters, digits, hyphen, underscore, single slashes.' },
				{ name: 'published', label: 'Publish immediately', type: 'checkbox', help: 'Unchecked saves the page unpublished.' },
				...declared.map((field) => ({
					name: `value:${field.fieldname}`, label: titleCase(field.label || field.fieldname), required: !!field.reqd,
					type: field.fieldtype === 'Check' ? 'checkbox' : field.fieldtype === 'Int' ? 'number' : 'text',
					fieldtype: field.fieldtype,
				})),
			],
			prefill: (args) => ({
				title: args.title, route: args.route, published: !!args.published,
				...Object.fromEntries(Object.entries(args.values || {}).map(([key, value]) => [`value:${key}`, value])),
			}),
			args(values, context, fields) {
				const out = {};
				for (const field of fields.filter((item) => item.name.startsWith('value:'))) {
					const raw = values[field.name];
					if (field.type === 'checkbox') out[field.name.slice(6)] = !!raw;
					else if (field.type === 'number') { if (raw !== '') out[field.name.slice(6)] = Number(raw); }
					else if (raw !== '') out[field.name.slice(6)] = raw;
				}
				return { title: values.title.trim(), route: values.route.trim(), published: !!values.published, values: out };
			},
			preflight: async () => (window.frappe?.model?.can_create?.('Web Page') === false
				? [DENIED_COPY.page_create_denied] : []),
			check: (result, context, args) => result.template === context.docname
				&& result.template_revision === context.modified && result.route === args.route
				&& result.published === args.published,
			describe: (result) => [
				['Title', result.title], ['Route', `/${result.route}`],
				['Visible to', result.published ? 'Anyone who can open the website' : 'Nobody until it is published'],
				...Object.entries(result.values || {}).map(([key, value]) => [titleCase(key), String(value)]),
				['Reviewed template revision', result.template_revision],
			],
			confirmed: (result) => ['created_published', 'created_unpublished'].includes(result.status)
				&& typeof result.page_name === 'string',
			success: (result) => (result.published
				? `Web Page ${result.page_name} created and published at /${result.route}.`
				: `Web Page ${result.page_name} created and left unpublished.`),
			link: (result) => (result.published
				? { href: safeRoute(`/${result.route}`), label: 'Open the Web Page' } : null),
		};
	}

	function reportCard(form) {
		const doc = form.doc;
		if (form.doctype !== 'Report' || doc.report_type !== 'Report Builder' || doc.is_standard === 'Yes'
			|| !doc.ref_doctype) return null;
		let saved = {};
		try { saved = JSON.parse(doc.json || '{}') || {}; } catch { saved = {}; }
		const columns = (Array.isArray(saved.fields) ? saved.fields : [])
			.filter((entry) => Array.isArray(entry) && entry[1] === doc.ref_doctype).map((entry) => entry[0]);
		const filters = (Array.isArray(saved.filters) ? saved.filters : [])
			.filter((entry) => Array.isArray(entry) && entry.length === 4 && entry[0] === doc.ref_doctype)
			.map((entry) => [entry[1], entry[2], entry[3]]);
		return {
			kind: 'report_builder_save', api: REPORT_API, propose: 'propose_report_save', confirm: 'confirm_report_save',
			heading: 'Save Report Builder report',
			hint: 'Saves columns, filters and page length. Query and script reports are never changed.',
			reviewLabel: 'Review report',
			confirmLabel: () => 'Save report',
			fields: [
				{ name: 'fields', label: 'Columns', value: columns.join(', '), help: 'Field names of the source DocType, comma-separated.' },
				{ name: 'page_length', label: 'Rows per page', type: 'number', value: String(saved.page_length || 20) },
			],
			prefill: (args) => ({ fields: (args.fields || []).join(', '), page_length: String(args.page_length ?? 20) }),
			args: (values, context) => ({
				report_name: context.docname, ref_doctype: doc.ref_doctype, fields: splitList(values.fields),
				filters, page_length: Number(values.page_length),
			}),
			preflight: async () => (form.has_perm?.('write') === false ? [DENIED_COPY.page_create_denied] : []),
			check: (result, context) => result.report_name === context.docname
				&& result.reviewed_revision === context.modified && Array.isArray(result.fields),
			describe: (result) => [
				['Report', result.report_name], ['Source', result.ref_doctype], ['Columns', result.fields.join(', ')],
				...(result.removed_fields?.length ? [['Hidden from you, dropped', result.removed_fields.join(', ')]] : []),
				['Filters kept', String((result.filters || []).length)], ['Rows per page', String(result.page_length)],
				['Reviewed revision', result.reviewed_revision],
			],
			preview(result) {
				const preview = result.preview;
				if (!preview || !Array.isArray(preview.columns) || !Array.isArray(preview.rows)) return null;
				const table = element('table', 'huf-deskai-preview-table');
				const head = element('tr');
				preview.columns.forEach((name) => head.append(element('th', '', String(name))));
				table.append(head);
				preview.rows.forEach((row) => {
					const tr = element('tr');
					row.forEach((cell) => tr.append(element('td', '', cell === null || cell === undefined ? '-' : String(cell))));
					table.append(tr);
				});
				const wrap = element('div', 'huf-deskai-preview');
				wrap.tabIndex = 0;
				wrap.setAttribute('role', 'region');
				wrap.setAttribute('aria-label', 'Preview rows');
				wrap.append(table);
				return wrap;
			},
			confirmed: (result) => result.status === 'saved' && typeof result.settings_sha256 === 'string',
			success: (result) => `Report ${result.report_name} saved with ${result.fields.length} columns.`,
			link: () => null,
		};
	}

	const CARD_BUILDERS = {
		desk_page_register: deskPageCard,
		web_page_create: webPageCard,
		report_builder_save: reportCard,
	};

	function actionCardsFor({ context, settings }) {
		const form = window.cur_frm;
		if (!form || !context.doctype || form.doctype !== context.doctype || form.doc?.name !== context.docname
			|| !sameContext(context, currentContext())) return [];
		return Object.entries(CARD_BUILDERS)
			.filter(([kind]) => settings.allowed_actions?.includes(kind))
			.map(([, build]) => build(form))
			.filter(Boolean);
	}

	function failureText(failure, spec) {
		if (failure.exceptionType === 'TimestampMismatchError') {
			return 'This document changed after your review. Use Review again to check the latest revision.';
		}
		if (failure.exceptionType === 'PermissionError') {
			return failure.serverMessage || 'You are not permitted to do this.';
		}
		return failure.serverMessage || `${spec.heading} could not be completed. Check the values and try again.`;
	}

	function mountActionCard(body, initialContext, spec) {
		let context = initialContext;
		const id = `huf-deskai-${spec.kind}`;
		const section = element('section', 'huf-deskai-publish huf-deskai-action');
		section.setAttribute('aria-labelledby', `${id}-heading`);
		const heading = element('h3', '', spec.heading);
		heading.id = `${id}-heading`;
		const hint = element('p', 'huf-deskai-draft-target', spec.hint);
		const target = element('p', 'huf-deskai-draft-target', `${context.doctype} ${context.docname} · ${revisionLabel(context.modified)}`);
		const denied = element('div', 'huf-deskai-denied');
		denied.setAttribute('role', 'alert');
		denied.hidden = true;
		const form = element('div', 'huf-deskai-fields');
		const inputs = new Map();
		for (const field of spec.fields) {
			const wrap = element('div', field.type === 'checkbox' ? 'huf-deskai-field huf-deskai-field-check' : 'huf-deskai-field');
			const label = element('label', '', field.label + (field.required ? ' (required)' : ''));
			const input = element('input', 'huf-deskai-input');
			input.id = `${id}-${field.name.replace(/[^a-z0-9]/gi, '-')}`;
			input.type = field.type || 'text';
			input.maxLength = 5000;
			if (field.placeholder) input.placeholder = field.placeholder;
			if (field.required) { input.required = true; input.setAttribute('aria-required', 'true'); }
			label.htmlFor = input.id;
			if (field.value !== undefined) input.value = field.value;
			if (field.help) {
				const help = element('span', 'huf-deskai-help', field.help);
				help.id = `${input.id}-help`;
				input.setAttribute('aria-describedby', help.id);
				wrap.append(...(field.type === 'checkbox' ? [input, label, help] : [label, input, help]));
			} else wrap.append(...(field.type === 'checkbox' ? [input, label] : [label, input]));
			inputs.set(field.name, input);
			form.append(wrap);
		}
		const reviewNote = element('p', 'huf-deskai-review-note');
		reviewNote.hidden = true;
		const details = element('dl', 'huf-deskai-diff');
		details.hidden = true;
		const previewSlot = element('div');
		const review = actionButton(spec.reviewLabel);
		const confirm = actionButton('');
		const cancel = actionButton('Cancel');
		const error = element('p', 'huf-deskai-publish-error');
		error.setAttribute('role', 'alert');
		const status = element('p', 'huf-deskai-status', 'Nothing is changed until you confirm the review.');
		status.setAttribute('role', 'status');
		const actions = element('div', 'huf-deskai-draft-actions huf-deskai-publish-actions');
		actions.append(review, confirm, cancel, error);
		const linkSlot = element('div');
		section.append(heading, hint, target, denied, form, reviewNote, details, previewSlot, actions, status, linkSlot);
		body.append(section);

		let proposal;
		let proposedResult;
		let voiceOrigin = false;
		let pendingVoice = false;
		let pending = false;
		let blocked = false;
		let done = false;
		let kept = false; // reviewed details stay visible after a failed confirm
		let stale = false;
		const read = () => Object.fromEntries([...inputs].map(([name, input]) => [name, input.type === 'checkbox' ? input.checked : input.value]));

		function sync() {
			review.hidden = !!proposal || done;
			review.textContent = kept ? 'Review again' : spec.reviewLabel;
			confirm.hidden = cancel.hidden = !proposal;
			details.hidden = !proposal && !kept;
			previewSlot.hidden = !proposal && !kept;
			reviewNote.hidden = !kept;
			form.hidden = !!proposal || done || kept;
			status.hidden = !status.textContent;
			review.disabled = pending || blocked;
			confirm.disabled = cancel.disabled = pending;
			for (const input of inputs.values()) input.disabled = pending || blocked;
			error.hidden = !error.textContent;
		}
		function current() {
			if (body.isConnected && sameContext(context, currentContext()) && !window.cur_frm.is_dirty()) return true;
			error.textContent = 'This form changed. Save any edits and reload it, then review again.';
			status.textContent = '';
			proposal = undefined;
			sync();
			return false;
		}
		function build() {
			const args = spec.args(read(), context, spec.fields);
			return {
				args,
				payload: {
					version: 1,
					context,
					action: {
						version: 1,
						kind: spec.kind,
						target: { doctype: context.doctype, docname: context.docname },
						context_id: context.context_id,
						expected_revision: context.modified,
						idempotency_key: contextId(),
						args,
					},
				},
			};
		}

		spec.preflight?.(context).then((reasons) => {
			if (!reasons.length || !section.isConnected) return;
			blocked = true;
			denied.replaceChildren(element('strong', '', 'Not available to you'), ...reasons.map((text) => element('p', '', text)));
			denied.hidden = false;
			status.textContent = 'This action is not available, so no review can be started.';
			sync();
		}).catch(() => {});

		review.addEventListener('click', async () => {
			if (pending || blocked) return;
			if (stale) {
				try { await window.cur_frm.reload_doc?.(); } catch { /* current() below reports a changed form */ }
				const fresh = currentContext();
				if (fresh) {
					context = fresh;
					target.textContent = `${context.doctype} ${context.docname} · ${revisionLabel(context.modified)}`;
				}
			}
			if (!current()) return;
			const origin = pendingVoice;
			pendingVoice = false;
			const { args, payload } = build();
			pending = true;
			error.textContent = '';
			status.textContent = 'Preparing review…';
			sync();
			try {
				const result = await call(`${spec.api}.${spec.propose}`, { payload });
				if (!current()) return;
				if (origin && !voice.live) {
					error.textContent = VOICE_STALE;
					status.textContent = 'This voice proposal is no longer valid.';
					return;
				}
				if (result?.version !== 1 || !result.approval_id || !spec.check(result, context, args)) {
					throw new Error('Unexpected proposal');
				}
				// A spoken proposal's approval belongs to the call: a drop, stop or policy change revokes it.
				if (origin) {
					const adopted = await call(`${VOICE_API}.adopt_approval`, { session_id: voice.sessionId, approval_id: result.approval_id });
					if (!adopted?.adopted) { error.textContent = VOICE_STALE; status.textContent = 'This voice proposal is no longer valid.'; return; }
				}
				voiceOrigin = origin;
				kept = stale = false;
				proposal = { ...payload, approval_id: result.approval_id };
				proposedResult = result;
				details.replaceChildren(...spec.describe(result).flatMap(([label, value]) => [
					element('dt', '', label), element('dd', '', String(value)),
				]));
				previewSlot.replaceChildren(...(spec.preview?.(result) ? [spec.preview(result)] : []));
				confirm.textContent = spec.confirmLabel(result);
				status.textContent = 'Check the details above, then confirm.';
			} catch (failure) {
				error.textContent = failureText(failure, spec);
				status.textContent = '';
			} finally {
				pending = false;
				sync();
				focusVisible(proposal ? confirm : review);
			}
		});
		cancel.addEventListener('click', () => {
			if (pending) return;
			proposal = proposedResult = undefined;
			voiceOrigin = kept = stale = false;
			error.textContent = '';
			status.textContent = 'Nothing is changed until you confirm the review.';
			sync();
			focusVisible(review);
		});
		confirm.addEventListener('click', async () => {
			if (pending || !proposal || !current()) return;
			if (voiceOrigin && !voice.live) return invalidate(VOICE_STALE);
			pending = true;
			error.textContent = '';
			status.textContent = 'Confirming…';
			sync();
			try {
				const result = await call(`${spec.api}.${spec.confirm}`, { payload: proposal });
				if (result?.version !== 1 || !spec.confirmed(result)) throw new Error('Unexpected confirmation');
				status.textContent = spec.success(result);
				done = true;
				voiceOrigin = false;
				proposal = proposedResult = undefined;
				const link = spec.link(result);
				if (link?.href) {
					const anchor = element('a', 'huf-deskai-studio-link', link.label);
					anchor.href = link.href;
					anchor.target = '_blank';
					anchor.rel = 'noopener';
					linkSlot.replaceChildren(anchor);
				}
				if (result.status === 'queued') trackBuild(result.build_id, { status, error, linkSlot, alive: current, failureMessage: (failure) => failureText(failure, spec) });
			} catch (failure) {
				// Keep the reviewed target, revision and details beside the one error message.
				stale = failure.exceptionType === 'TimestampMismatchError';
				kept = true;
				proposal = proposedResult = undefined;
				// One message only: the reason lives in the top banner, not beside Review again.
				reviewNote.textContent = `Not applied. ${failureText(failure, spec)} Reviewed at revision ${context.modified}${stale ? ', which is no longer current' : ''}.`;
				status.textContent = '';
				error.textContent = '';
			} finally {
				pending = false;
				sync();
				focusVisible(done ? linkSlot.querySelector('a') || section : review);
				if (kept) {
					revealCard(section);
					reviewNote.scrollIntoView?.({ block: 'nearest' });
					review.scrollIntoView?.({ block: 'nearest' });
				}
			}
		});
		function invalidate(message) {
			if (!(voiceOrigin || pendingVoice) || done) return false;
			proposal = proposedResult = undefined;
			voiceOrigin = pendingVoice = kept = stale = false;
			error.textContent = message;
			status.textContent = 'This voice proposal is no longer valid. Nothing was changed.';
			sync();
			return true;
		}
		function prefill(args) {
			const values = spec.prefill?.(args);
			if (!values || pending || blocked || done) return false;
			proposal = proposedResult = undefined;
			kept = stale = false;
			for (const [name, input] of inputs) {
				if (!(name in values)) continue;
				if (input.type === 'checkbox') input.checked = !!values[name];
				else input.value = String(values[name]);
			}
			error.textContent = '';
			pendingVoice = true;
			sync();
			review.click();
			return true;
		}
		cardControllers.set(spec.kind, { section, prefill, invalidate, heading: spec.heading,
			focus: () => focusVisible(proposal ? confirm : review) });
		sync();
	}

	/* Live voice. One call at a time; the call survives route changes by re-attaching its view. The relay
	   only ever turns a spoken request into a proposal. A proposal opens the same review card as text and
	   nothing changes until the person presses that card's own confirm control. */
	const VOICE_START = 'huf.ai.voice.api.start_session';
	const VOICE_API = 'huf.ai.deskai.voice_actions';
	const VOICE_RATE = 24000;
	const VOICE_STALE = 'The voice call ended, so this proposal is no longer valid. Ask again or review it from text.';
	const VOICE_LABEL = {
		connecting: 'Connecting',
		listening: 'Listening',
		speaking: 'Speaking',
		muted: 'Muted',
		interrupted: 'Interrupted',
		disconnected: 'Disconnected',
		mic_blocked: 'Microphone blocked',
		error: 'Error',
	};
	// Glyphs for the states a person must tell apart at a glance; the others keep their CSS shapes.
	const VOICE_GLYPH = { disconnected: 'wifi-off', mic_blocked: 'mic-off', error: 'alert-circle' };
	const VOICE_SPOKEN = {
		connecting: 'Connecting to voice.',
		listening: 'Listening.',
		speaking: 'Speaking.',
		muted: 'Muted. The microphone is not sending audio.',
		interrupted: 'Interrupted.',
		disconnected: 'Disconnected.',
		mic_blocked: 'Microphone blocked.',
		error: 'Voice could not start.',
	};
	const voice = {
		live: false, mode: 'idle', server: null, muted: false, sessionId: null, conversationId: undefined,
		seq: 0, transcript: [], proposal: null, note: '', ws: null, audio: null, view: null, context: null,
		agent: null, streamId: null, starting: false, heldUntil: 0, holdTimer: null, dock: null,
	};
	const VOICE_HOLD_MS = 1200;

	function voiceDisplay() {
		if (voice.mode === 'idle') return null;
		if (['disconnected', 'connecting', 'mic_blocked', 'error'].includes(voice.mode)) return voice.mode;
		if (voice.muted) return 'muted';
		return voice.server || 'listening';
	}

	function createAudio() {
		let capture;
		let playback;
		let stream;
		let node;
		let source;
		let nextAt = 0;
		const playing = new Set();
		let muted = false;
		const Ctor = () => window.AudioContext || window.webkitAudioContext;
		return {
			async start(onFrame) {
				stream = await navigator.mediaDevices.getUserMedia({ audio: true });
				capture = new (Ctor())();
				playback = new (Ctor())();
				source = capture.createMediaStreamSource(stream);
				node = capture.createScriptProcessor(4096, 1, 1);
				node.onaudioprocess = (event) => {
					if (muted) return;
					const input = event.inputBuffer.getChannelData(0);
					const ratio = capture.sampleRate / VOICE_RATE;
					const out = new Int16Array(Math.floor(input.length / ratio));
					for (let i = 0; i < out.length; i += 1) {
						const sample = Math.max(-1, Math.min(1, input[Math.floor(i * ratio)]));
						out[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
					}
					onFrame(out.buffer);
				};
				source.connect(node);
				const silent = capture.createGain();
				silent.gain.value = 0;
				node.connect(silent);
				silent.connect(capture.destination);
			},
			play(buffer) {
				if (!playback) return;
				const pcm = new Int16Array(buffer);
				const floats = new Float32Array(pcm.length);
				for (let i = 0; i < pcm.length; i += 1) floats[i] = pcm[i] / 0x8000;
				const audio = playback.createBuffer(1, floats.length, VOICE_RATE);
				audio.copyToChannel(floats, 0);
				const sink = playback.createBufferSource();
				sink.buffer = audio;
				sink.connect(playback.destination);
				const at = Math.max(playback.currentTime, nextAt);
				sink.start(at);
				nextAt = at + audio.duration;
				playing.add(sink);
				sink.onended = () => playing.delete(sink);
			},
			flush() {
				for (const sink of playing) { try { sink.stop(); } catch { /* already stopped */ } }
				playing.clear();
				nextAt = 0;
			},
			setMuted(value) { muted = value; },
			stop() {
				this.flush();
				if (node) { node.onaudioprocess = null; node.disconnect(); node = null; }
				source?.disconnect();
				source = null;
				stream?.getTracks().forEach((track) => track.stop());
				stream = null;
				for (const context of [capture, playback]) context?.close?.().catch?.(() => {});
				capture = playback = null;
			},
		};
	}

	function voiceNote(text) {
		voice.note = text || '';
		voice.view?.render();
	}

	function voiceInvalidate(reason) {
		const had = voice.proposal;
		voice.proposal = null;
		for (const controller of cardControllers.values()) controller.invalidate(reason);
		if (had) voice.proposal = { ...had, stale: true, reason };
		voice.view?.render();
	}

	function voiceEnd(mode, note) {
		const audio = voice.audio;
		const ws = voice.ws;
		voice.audio = null;
		voice.ws = null;
		voice.live = false;
		voice.mode = mode;
		voice.server = null;
		voice.muted = false;
		voice.note = note || '';
		if (ws) { ws.onclose = ws.onerror = ws.onmessage = null; try { ws.close(); } catch { /* closed */ } }
		audio?.stop();
		voiceInvalidate(VOICE_STALE);
		voice.view?.render(true);
	}

	function voiceFrame(raw) {
		let event;
		try { event = JSON.parse(raw); } catch { return; }
		if (!event || typeof event !== 'object') return;
		if (event.type === 'huf.deskai.voice_state') {
			if (event.version !== 1 || event.session_id !== voice.sessionId || !(event.sequence > voice.seq)
				|| !VOICE_LABEL[event.state]) return;
			voice.seq = event.sequence;
			clearTimeout(voice.holdTimer);
			if (event.state === 'interrupted') { voice.audio?.flush(); voice.heldUntil = Date.now() + VOICE_HOLD_MS; }
			else if (event.state === 'listening' && voice.server === 'interrupted' && Date.now() < voice.heldUntil) {
				// The relay returns to listening at once; keep "Interrupted" on screen long enough to be read.
				voice.holdTimer = setTimeout(() => {
					if (voice.live && voice.server === 'interrupted') { voice.server = 'listening'; voice.view?.render(true); }
				}, voice.heldUntil - Date.now());
				return;
			}
			if (event.state === 'disconnected') return voiceEnd('disconnected', 'The call ended on the server.');
			if (event.state === 'connecting') return;
			voice.server = event.state;
			voice.view?.render(true);
		} else if (event.type === 'huf.deskai.proposal') voiceProposal(event);
		else if ((event.type === 'response.audio_transcript.delta' || event.type === 'response.output_audio_transcript.delta') && event.delta) {
			voice.streamId = voice.streamId || `agent-${Date.now()}`;
			voiceTurn(voice.streamId, 'agent', event.delta, true);
		} else if (event.type === 'response.audio_transcript.done' || event.type === 'response.output_audio_transcript.done') {
			voiceTurn(voice.streamId || event.item_id || `agent-${Date.now()}`, 'agent', event.transcript || '', false);
			voice.streamId = null;
		} else if (event.type === 'conversation.item.input_audio_transcription.completed' && event.transcript) {
			voiceTurn(event.item_id || `you-${Date.now()}`, 'you', String(event.transcript).trim(), false);
		}
	}

	function voiceTurn(id, who, text, append) {
		const turn = voice.transcript.find((item) => item.id === id);
		if (turn) turn.text = append ? turn.text + text : text;
		else voice.transcript.push({ id, who, text });
		if (voice.transcript.length > 200) voice.transcript.shift();
		voice.view?.render();
	}

	function voiceProposal(event) {
		const action = event.action;
		const live = voice.live && event.session_id === voice.sessionId && event.version === 1;
		const controller = action && cardControllers.get(action.kind);
		const context = voice.context;
		const fits = live && controller?.section.isConnected && typeof event.approval_id === 'string'
			&& context && action.target?.doctype === context.doctype && action.target?.docname === context.docname
			&& action.expected_revision === context.modified && sameContext(context, currentContext());
		if (!fits) {
			voice.proposal = {
				kind: action?.kind, heading: controller?.heading || 'an action', stale: true,
				reason: live ? 'This proposal does not match the page on screen, so it was not opened.' : VOICE_STALE,
			};
			return voice.view?.render(true);
		}
		voice.proposal = { kind: action.kind, heading: controller.heading, callId: event.call_id, stale: false };
		voice.view?.render(true);
		controller.prefill(action.args || {});
		controller.focus();
	}

	async function voiceSetContext() {
		// The relay registers the session after its first frappe connect, which is slow on a cold sidecar.
		for (let attempt = 0; attempt < 40; attempt += 1) {
			if (!voice.live) return false;
			try {
				await call(`${VOICE_API}.set_context`, { session_id: voice.sessionId, context: voice.context });
				return true;
			} catch {
				await new Promise((resolve) => setTimeout(resolve, 500));
			}
		}
		return false;
	}

	async function voiceStart() {
		if (voice.starting || voice.live) return;
		const { agent } = voice;
		voice.starting = true;
		voice.mode = 'connecting';
		voice.live = true;
		voice.note = '';
		voice.server = null;
		voice.muted = false;
		voice.seq = 0;
		voice.view?.render(true);
		try {
			const response = await call(VOICE_START, { agent, conversation_id: voice.conversationId });
			if (!voice.live) return;
			if (response?.engine !== 'litellm_realtime' || !response.session_id || !response.sidecar_ws_path) {
				throw new Error('engine');
			}
			voice.sessionId = response.session_id;
			if (response.conversation_id) voice.conversationId = response.conversation_id;
			voice.audio = createAudio();
			const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
			const ws = response.sidecar_token && response.sidecar_ws_base_path
				? new WebSocket(`${scheme}//${window.location.host}${response.sidecar_ws_base_path}`, ['huf-voice', response.sidecar_token])
				: new WebSocket(`${scheme}//${window.location.host}${response.sidecar_ws_path}`);
			ws.binaryType = 'arraybuffer';
			voice.ws = ws;
			ws.onmessage = (event) => {
				if (typeof event.data === 'string') voiceFrame(event.data);
				else voice.audio?.play(event.data);
			};
			ws.onclose = ws.onerror = () => {
				if (voice.live) voiceEnd('disconnected', 'The connection was lost. Start voice again to continue; nothing was changed.');
			};
			await new Promise((resolve, reject) => {
				ws.onopen = resolve;
				const fail = () => reject(new Error('socket'));
				ws.addEventListener('error', fail, { once: true });
				ws.addEventListener('close', fail, { once: true });
			});
			if (!voice.live || voice.ws !== ws) return;
			ws.onclose = ws.onerror = () => {
				if (voice.live) voiceEnd('disconnected', 'The connection was lost. Start voice again to continue; nothing was changed.');
			};
			if (!(await voiceSetContext())) throw new Error('context');
			await voice.audio.start((pcm) => { if (ws.readyState === 1 && !voice.muted) ws.send(pcm); });
			if (voice.live && voice.mode === 'connecting') voice.mode = 'live';
			voice.view?.render(true);
		} catch (failure) {
			const mic = failure && (failure.name === 'NotAllowedError' || failure.name === 'NotFoundError');
			if (voice.live || voice.starting) {
				let note = 'Voice could not start. Check that live voice is set up for this assistant, then try again.';
				if (mic) note = 'The microphone is blocked or missing. Allow it in the browser, then try again.';
				if (failure?.message === 'engine') note = 'Live control needs the realtime voice engine, which this assistant does not use.';
				voiceEnd(mic ? 'mic_blocked' : 'error', note);
			}
		} finally {
			voice.starting = false;
			voice.view?.render();
		}
	}

	async function voiceStop() {
		const sessionId = voice.sessionId;
		const was = voice.live;
		voiceEnd('disconnected', 'Voice stopped. Nothing was changed.');
		if (was && sessionId) {
			try { await call(`${VOICE_API}.stop_session`, { session_id: sessionId }); } catch { /* the call is closed locally either way */ }
		}
	}

	function voiceMute() {
		if (!voice.live || voice.mode !== 'live') return;
		voice.muted = !voice.muted;
		voice.audio?.setMuted(voice.muted);
		voice.view?.render(true);
		call(`${VOICE_API}.report_state`, { session_id: voice.sessionId, state: voice.muted ? 'muted' : 'listening' }).catch(() => {});
	}

	function voiceInterrupt() {
		if (!voice.live || voice.mode !== 'live' || voice.server !== 'speaking') return;
		voice.audio?.flush();
		try { voice.ws?.send(JSON.stringify({ type: 'response.cancel' })); } catch { /* socket closing */ }
		voice.server = 'interrupted';
		voice.heldUntil = Date.now() + VOICE_HOLD_MS;
		voice.view?.render(true);
		call(`${VOICE_API}.report_state`, { session_id: voice.sessionId, state: 'interrupted' }).catch(() => {});
	}

	function voiceAttach(body, bootstrap) {
		const { settings, context } = bootstrap;
		if (!settings.voice_enabled || !settings.default_agent) { voice.view = null; return; }
		voice.agent = settings.default_agent;
		const moved = voice.context && !sameContext(voice.context, context);
		voice.context = context;
		const section = element('section', 'huf-deskai-publish huf-deskai-voice');
		section.setAttribute('aria-labelledby', 'huf-deskai-voice-heading');
		const help = element('p', 'huf-deskai-voice-help', 'Talk instead of typing. Your browser will ask for microphone access.');
		const heading = element('h3', '', `Voice · ${contextLabel(context)}`);
		heading.id = 'huf-deskai-voice-heading';
		const state = element('p', 'huf-deskai-voice-state');
		const announcer = element('p', 'huf-deskai-sr');
		announcer.setAttribute('role', 'status');
		announcer.setAttribute('aria-live', 'polite');
		const note = element('p', 'huf-deskai-voice-note');
		note.setAttribute('role', 'status');
		const controls = element('div', 'huf-deskai-voice-controls');
		const start = actionButton('Start voice');
		const mute = actionButton('Mute');
		const interrupt = actionButton('Interrupt');
		const stop = actionButton('Stop');
		interrupt.setAttribute('aria-label', 'Interrupt the assistant');
		stop.setAttribute('aria-label', 'Stop voice');
		controls.append(start, mute, interrupt, stop);
		const log = element('div', 'huf-deskai-voice-log');
		log.setAttribute('role', 'log');
		log.setAttribute('aria-label', 'Live transcript');
		log.tabIndex = 0;
		const proposal = element('div', 'huf-deskai-voice-proposal');
		proposal.setAttribute('role', 'status');
		const proposalText = element('span');
		const review = actionButton('Review');
		proposal.append(proposalText, review);
		const back = actionButton('Return to text');
		back.className = 'huf-deskai-voice-back';
		section.append(heading, help, note, log, proposal, back);
		body.prepend(section);
		// The status and the call controls live in a dock pinned to the bottom of the panel, between the
		// scrolling body and the composer, so Mute, Interrupt and Stop stay reachable while a card is open.
		const dock = element('div', 'huf-deskai-voice-dock');
		dock.setAttribute('role', 'group');
		dock.setAttribute('aria-label', 'Voice call');
		dock.append(state, announcer, controls);
		body.after(dock);
		const previousDock = voice.dock;
		if (previousDock && previousDock !== dock) previousDock.remove();
		voice.dock = dock;

		let spoken = '';
		const view = {
			render(announce) {
				const shown = voiceDisplay();
				const label = shown ? VOICE_LABEL[shown] : 'Voice is off';
				const glyph = shown && (VOICE_GLYPH[shown] || (shown === 'connecting' ? 'spinner' : null));
				const mark = glyph === 'spinner' ? element('span', 'huf-deskai-spinner') : glyph ? icon(glyph) : null;
				mark?.setAttribute('aria-hidden', 'true');
				state.replaceChildren(...(mark ? [mark] : []), document.createTextNode(label));
				state.dataset.state = shown || 'off';
				if (glyph) state.dataset.glyph = glyph; else delete state.dataset.glyph;
				help.hidden = voice.mode !== 'idle' || !!voice.transcript.length;
				if (announce && shown && VOICE_SPOKEN[shown] !== spoken) {
					spoken = VOICE_SPOKEN[shown];
					announcer.textContent = spoken;
				}
				const active = voice.live && voice.mode === 'live';
				start.hidden = voice.live;
				start.textContent = voice.mode === 'mic_blocked' ? 'Try again'
					: ['disconnected', 'error'].includes(voice.mode) ? 'Start voice again' : 'Start voice';
				start.disabled = voice.starting;
				mute.hidden = interrupt.hidden = !voice.live;
				stop.hidden = !voice.live;
				mute.disabled = !active;
				mute.textContent = voice.muted ? 'Unmute' : 'Mute';
				mute.setAttribute('aria-pressed', String(voice.muted));
				interrupt.disabled = !(active && voice.server === 'speaking');
				interrupt.setAttribute('aria-disabled', String(interrupt.disabled));
				note.textContent = voice.note;
				note.hidden = !voice.note;
				log.hidden = !voice.transcript.length;
				log.replaceChildren(...voice.transcript.map((turn) => {
					const row = element('p', `huf-deskai-voice-turn ${turn.who}`);
					row.append(element('strong', '', turn.who === 'you' ? 'You: ' : 'Assistant: '), document.createTextNode(turn.text));
					return row;
				}));
				log.scrollTop = log.scrollHeight;
				proposal.hidden = !voice.proposal;
				proposal.classList.toggle('stale', !!voice.proposal?.stale);
				if (voice.proposal) {
					proposalText.textContent = voice.proposal.stale
						? `Proposed action: ${voice.proposal.heading}. ${voice.proposal.reason}`
						: `Proposed action: ${voice.proposal.heading}`;
					review.hidden = !!voice.proposal.stale;
				}
				back.hidden = !voice.transcript.length && voice.mode === 'idle';
			},
		};
		start.addEventListener('click', () => { voiceStart(); });
		mute.addEventListener('click', voiceMute);
		interrupt.addEventListener('click', voiceInterrupt);
		stop.addEventListener('click', () => { voiceStop().then(() => focusVisible(start)); });
		review.addEventListener('click', () => cardControllers.get(voice.proposal?.kind)?.focus());
		back.addEventListener('click', async () => {
			if (voice.live) await voiceStop();
			voice.mode = 'idle';
			voice.note = 'Back to text. This conversation keeps its transcript and continues if you start voice again.';
			view.render();
			focusVisible(start);
		});
		voice.view = view;
		if (moved && voice.live) {
			voiceInvalidate('The page changed, so this proposal is no longer valid.');
			call(`${VOICE_API}.set_context`, { session_id: voice.sessionId, context }).catch(() => {});
		}
		view.render();
	}

	// ---- Text conversation: model tool results render inline in the transcript ------------
	// The assistant's proposal tools return the review plus the exact confirm payload, so the
	// inline card needs no propose round trip: one Apply posts that payload to its confirm endpoint.

	const CHAT_RUN = 'huf.ai.chat_api.run_agent_sync_chat';
	const CHAT_STAMP = 'huf.ai.deskai.tools.session.set_conversation_context';
	const CHAT_SOFT_TIMEOUT_MS = 120000;
	const ASK_PLACEHOLDER = 'Ask anything\u2026';
	const askPlaceholder = () => agentDisplay(chat.settings).placeholder || ASK_PLACEHOLDER;
	const PENDING_RESOLVE = 'huf.ai.deskai.pending_actions.resolve';
	const PENDING_STATE = 'huf.ai.deskai.pending_actions.state';
	const PENDING_EXPIRED = 'This approval has expired. Ask the assistant again.';

	// A tool asked for a human approval (huf.ai.deskai.pending_actions): Approve runs the stored
	// action once on the server; the chat text is never the approval.
	function outcomeText(out) {
		const kind = out?.status || 'done';
		const result = out?.result;
		const detail = result && typeof result === 'object' ? (result.message || result.summary || (result.name ? `${result.doctype || 'Record'} ${result.name}` : '')) : '';
		return kind === 'done' ? `Done.${detail ? ' ' + detail : ''}`
			: kind === 'cancelled' ? 'Cancelled. Nothing was changed.'
				: out?.message || 'The action failed.';
	}

	function pendingActionCard(result) {
		const action = result.pending_action || {};
		const card = element('div', 'huf-deskai-pending-card');
		card.setAttribute('role', 'group');
		card.dataset.pendingId = String(action.id || '');
		card.append(element('p', 'huf-deskai-pending-title', String(action.title || 'Needs your approval')));
		card.append(element('p', 'huf-deskai-pending-summary', String(action.summary || '')));
		if (Array.isArray(action.details) && action.details.length) {
			const list = element('dl', 'huf-deskai-pending-details');
			for (const row of action.details) list.append(element('dt', '', String(row.label)), element('dd', '', String(row.value)));
			card.append(list);
		}
		const bar = element('div', 'huf-deskai-pending-actions');
		const approve = actionButton(String(action.approve_label || 'Approve'));
		approve.classList.add('huf-deskai-pending-approve');
		const cancel = actionButton('Cancel');
		cancel.classList.add('huf-deskai-pending-cancel');
		const status = element('p', 'huf-deskai-pending-status', '');
		status.setAttribute('role', 'status');
		bar.append(approve, cancel);
		card.append(bar, status);
		const conversationId = chat.conversationId;
		const decide = async (decision) => {
			approve.disabled = true; cancel.disabled = true;
			status.textContent = decision === 'approve' ? 'Working\u2026' : 'Cancelling\u2026';
			try {
				const out = await call(PENDING_RESOLVE, { action_id: action.id, decision, conversation_id: conversationId });
				const kind = out?.status || 'done';
				card.dataset.state = kind;
				status.textContent = kind === 'already_resolved' ? (out?.outcome ? outcomeText(out.outcome) : 'This approval was already used.') : outcomeText(out);
				bar.hidden = true;
			} catch (failure) {
				const expired = Number(action.expires_at || 0) * 1000 < Date.now();
				card.dataset.state = expired ? 'expired' : 'failed';
				status.textContent = expired ? PENDING_EXPIRED : 'The approval could not be completed. Ask the assistant again.';
				bar.hidden = true;
			}
		};
		approve.addEventListener('click', () => decide('approve'));
		cancel.addEventListener('click', () => decide('cancel'));
		// A card re-rendered from history: ask the server whether it is still pending before offering live buttons.
		bar.hidden = true;
		call(PENDING_STATE, { action_id: action.id, conversation_id: conversationId }).then((st) => {
			if (st?.status === 'pending') { bar.hidden = false; return; }
			card.dataset.state = st?.status === 'resolved' ? (st.outcome?.status || 'done') : 'expired';
			status.textContent = st?.status === 'resolved' ? outcomeText(st.outcome || {}) : PENDING_EXPIRED;
		}).catch(() => {
			if (Number(action.expires_at || 0) * 1000 > Date.now()) bar.hidden = false;
			else { card.dataset.state = 'expired'; status.textContent = PENDING_EXPIRED; }
		});
		return card;
	}
	const GUIDE_PLACEHOLDER = 'Guide the agent while it works\u2026';
	const PLAN_PLACEHOLDER = 'Reply or edit the plan\u2026';
	const chat = {
		conversationId: null, busy: false, log: null, seen: new Set(), history: [],
		lastNavigation: null, token: 0, turnContext: null, pollMs: 700,
		runId: null, activity: null, planFirst: false, planCard: null, guidanceNodes: new Map(),
	};

	// G-27: a host page says what it is showing (e.g. the selected program) by setting
	// window.hufDeskaiPageContext to an object or a function returning one: { route?, ...flat scalar values }.
	// With `route` set, it applies only while that Desk route is open. Sanitized again on the server.
	function hostPageContext(route) {
		let raw = window.hufDeskaiPageContext;
		try { if (typeof raw === 'function') raw = raw(); } catch { return null; }
		if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
		const { route: forRoute, ...values } = raw;
		if (forRoute && String(forRoute) !== route) return null;
		const out = {};
		for (const [key, value] of Object.entries(values).slice(0, 12)) {
			if (!/^[a-z][a-z0-9_]{0,39}$/.test(key)) continue;
			if (value === null || ['string', 'number', 'boolean'].includes(typeof value)) out[key] = typeof value === 'string' ? value.slice(0, 200) : value;
		}
		return Object.keys(out).length ? out : null;
	}

	function chatContext() {
		let context = currentContext();
		if (!context) {
			// A form without a saved revision still has a route the assistant can read.
			const boot = window.frappe?.boot;
			const user = window.frappe?.session?.user;
			const site = boot && (boot.site_name || boot.sitename || boot.site);
			if (!user || !site) return null;
			const route = (frappe.get_route?.() || []).map(String).join('/') || window.location.pathname;
			context = { version: 1, context_id: contextId(), site: String(site), user: String(user), route,
				doctype: null, docname: null, modified: null };
		}
		const text = String(window.getSelection?.()?.toString?.() || '').trim().slice(0, 2000);
		if (text) context.selection = { kind: 'text', text };
		const elements = window.hufDeskaiPicker?.getRefs?.() || [];
		if (elements.length) context.elements = elements.slice(0, 5);
		// Open Desk dialogs travel as sanitized context (untrusted data), never inside the prompt.
		const dialogs = (window.hufDeskaiDialogs?.getOpenDialogs?.() || []).slice(0, 3);
		if (dialogs.length) context.dialogs = dialogs;
		const page = hostPageContext(context.route);
		if (page) context.page = page;
		return context;
	}

	function parseResult(raw) {
		if (raw && typeof raw === 'object') return raw;
		try { return JSON.parse(raw); } catch { return null; }
	}

	const KIND_HEADING = {
		studio_app_draft_create: 'Create Studio draft',
		app_blueprint_create: 'Create a Desk app',
		studio_draft_text: 'Change Studio text', studio_draft_patch: 'Edit Studio draft', studio_publish_page: 'Publish Studio page',
		web_page_create: 'Create Web Page', report_builder_save: 'Save report',
		desk_page_register: 'Register Desk page',
		builder_page_draft_create: 'Create website page draft', builder_draft_patch: 'Edit website page draft', builder_publish_page: 'Publish website page',
	};
	const KIND_CONFIRM = {
		studio_app_draft_create: 'Create draft',
		app_blueprint_create: 'Create app',
		studio_draft_text: 'Apply text change', studio_draft_patch: 'Apply draft edits', studio_publish_page: 'Publish page',
		web_page_create: (review) => (review.published ? 'Create and publish Web Page' : 'Create unpublished Web Page'),
		report_builder_save: 'Save report', desk_page_register: 'Register Desk page',
		builder_page_draft_create: 'Create page draft', builder_draft_patch: 'Apply draft edits', builder_publish_page: 'Publish page',
	};
	const REPORT_OPERATOR_LABELS = {
		'=': 'is', '!=': 'is not', '>': 'is greater than', '<': 'is less than',
		'>=': 'is at least', '<=': 'is at most', like: 'contains', 'not like': 'does not contain',
		in: 'is one of', 'not in': 'is not one of', before_today: 'is before today', timespan: 'is within',
	};
	function appBlueprintSections(blueprint) {
		const doctypes = Array.isArray(blueprint.doctypes) ? blueprint.doctypes : [];
		const labelsByDoctype = new Map(doctypes.map((doctype) => [doctype.name,
			new Map((doctype.fields || []).map((field) => [field.fieldname, field.label || titleCase(field.fieldname)]))]));
		const forms = doctypes.map((doctype) => {
			const fields = Array.isArray(doctype.fields) ? doctype.fields : [];
			const descriptions = fields.map((field) => {
				const markers = [field.required ? 'required' : '', field.in_list_view ? 'shown in list' : ''].filter(Boolean);
				return `${safeRecordText(field.label || titleCase(field.fieldname))}${markers.length ? ` (${markers.join(', ')})` : ''}`;
			});
			return [`${safeRecordText(doctype.name)} form`, `Fields: ${descriptions.join(', ') || 'None'}`];
		});
		const reports = (Array.isArray(blueprint.reports) ? blueprint.reports : []).map((report) => {
			const labels = labelsByDoctype.get(report.doctype) || new Map();
			const columns = (report.columns || []).map((field) => safeRecordText(labels.get(field) || titleCase(field)));
			const filters = (report.filters || []).map((row) => {
				if (!Array.isArray(row) || row.length !== 3) return 'A filter condition is present';
				const [field, operator, value] = row;
				const op = REPORT_OPERATOR_LABELS[operator];
				if (!op) return `${labels.get(field) || titleCase(field)} has a filter with an unsupported operator`;
				const operand = operator === 'before_today' ? ''
					: operator === 'timespan' ? ` ${String(value ?? '')}`
						: ` ${safeRecordText(Array.isArray(value) ? value.join(', ') : value)}`;
				return `${safeRecordText(labels.get(field) || titleCase(field))} ${op}${safeRecordText(operand)}`;
			});
			return [safeRecordText(report.name || 'Report'), `${safeRecordText(report.doctype)} · Columns: ${columns.join(', ')}${filters.length ? ` · Filters: ${filters.join('; ')}` : ' · No filters'}`];
		});
		return [
			['Forms', forms.length ? forms : [['Forms', 'No forms']]],
			['Reports', reports.length ? reports : [['Reports', 'No reports']]],
			['Access', [['Available to', `Staff with the ${safeRecordText(blueprint.role || 'Not specified')} role`],
				['Workspace', safeRecordText(blueprint.title || 'Not specified')]]],
		];
	}
	function appendDefinitionList(parent, rows) {
		const list = element('dl', 'huf-deskai-diff');
		for (const [label, value] of rows) list.append(element('dt', '', label), element('dd', '', String(value ?? '')));
		parent.append(list);
	}
	function safeRecordText(value) {
		return String(value ?? '')
			.replace(/<(script|style|iframe)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, ' [redacted content] ')
			.replace(/<[^>]*>/g, ' ')
			.replace(/\bbearer\s+[a-z0-9._~+\/-]+/gi, '[redacted]')
			.replace(/[\"']?(?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|password|secret|authorization|webhook[_ -]?token)[\"']?\s*[:=]\s*[\"']?[^\s,;\"'}]+/gi, '[redacted]')
			.slice(0, 1200);
	}
	// A patch diff holds text, a style map or nothing; never show "[object Object]".
	function changeText(value) {
		if (value === null || value === undefined || value === '') return 'none';
		return typeof value === 'object' ? JSON.stringify(value) : String(value);
	}
	function safeRecordRows(record) {
		if (Array.isArray(record)) return record.slice(0, 12).map((row, index) => {
			const label = row?.section || row?.heading || `Item ${index + 1}`;
			return [safeRecordText(label), safeRecordText(row?.text || row?.body || '')];
		}).filter(([, value]) => value);
		if (!record || typeof record !== 'object') return [];
		const fields = record.fields && typeof record.fields === 'object' && !Array.isArray(record.fields) ? record.fields : record;
		return Object.entries(fields)
			.filter(([key, value]) => !/(password|secret|token|credential|authorization|api.?key)/i.test(key)
				&& ['string', 'number', 'boolean'].includes(typeof value) && value !== '')
			.map(([key, value]) => [titleCase(key), safeRecordText(value)]).slice(0, 12);
	}
	function conditionText(filter) {
		return `records where ${Object.entries(filter || {}).map(([field, rule]) => `${field} ${(Array.isArray(rule) ? rule : ['=', rule]).map((part) => (Array.isArray(part) ? part.join(', ') : part)).join(' ')}`).join(' and ')}`;
	}
	// Which records a Builder page shows to visitors, in the server's words, plus what needs a second look.
	function exposureRows(exposure) {
		if (!exposure) return [['Records made public', 'None. This page shows only its own text.']];
		const personal = Array.isArray(exposure.personal_fields) ? exposure.personal_fields : [];
		return [
			['Records made public', safeRecordText(exposure.text || `${(exposure.fields || []).join(', ')} of ${exposure.doctype}`)],
			...(personal.length ? [['May be personal data', safeRecordText(personal.join(', '))]] : []),
			// A page can show records of several sources; name each one, not only the first.
			...(Array.isArray(exposure.also) ? exposure.also : []).map((other) => ['Also made public',
				safeRecordText(`${(other.fields || []).join(', ')} of ${other.doctype}: ${other.all_public ? 'every record' : conditionText(other.filter)}`)]),
		];
	}
	// A row with no label, or an empty "items" field, adds nothing the person can read.
	function hasRowContent([label, value]) {
		const empty = value == null || value === '' || (Array.isArray(value) && !value.length) || value === '[]';
		const name = String(label ?? '').trim();
		return !!name && !(empty && /^items?$/i.test(name));
	}
	const INLINE = {
		builder_page_draft_create: {
			rows: (review) => [['Page', safeRecordText(review.title)], ['Address', `/${safeRecordText(review.route)}`],
				['Page type', titleCase(String(review.archetype || 'simple'))],
				...exposureRows(review.exposure),
				['Visible to', 'Nobody until it is published']],
			confirmed: (r) => r.status === 'draft_created' && r.published !== true,
			success: () => 'Page draft saved in Builder. Nothing is published yet.',
			link: (r) => ({ href: safeRoute(r.editor_url), label: 'Open in Builder' }),
		},
		builder_draft_patch: {
			rows: (review) => {
				const diff = Array.isArray(review.diff) ? review.diff : [];
				return [
					['Page', safeRecordText(review.title || review.page)],
					...diff.slice(0, 12).map((change, index) => [titleCase(safeRecordText(change.what || `Change ${index + 1}`)),
						safeRecordText(`${changeText(change.before)} → ${changeText(change.after)}`)]),
					...(diff.length > 12 ? [['More', `+${diff.length - 12} more`]] : []),
					...(review.exposure ? exposureRows(review.exposure) : []),
					...(review.data_waits_for_publish ? [['Records appear', 'After the next publish. Visitors do not get them before that']] : []),
					['Visible to', review.live ? 'Nobody yet. The live page stays as it is until you publish' : 'Nobody until it is published'],
				];
			},
			confirmed: (r) => r.status === 'draft_updated' && r.draft_only === true,
			success: (r) => `Page draft updated (${r.changes ?? 0} change${r.changes === 1 ? '' : 's'}). Nothing is published yet.`,
			link: (r) => ({ href: safeRoute(r.editor_url), label: 'Open in Builder' }),
		},
		builder_publish_page: {
			rows: (review) => [['Page', safeRecordText(review.title || review.page)], ['Address', `/${safeRecordText(review.route)}`],
				['Visible to', review.guest_visible === false ? 'Signed-in users only' : 'Anyone on the internet, without signing in'],
				...exposureRows(review.exposure),
				...(review.becomes_home ? [['Home page', `This page also becomes the home page of the site${review.replaces_home ? `, instead of /${safeRecordText(review.replaces_home)}` : ''}`]] : []),
				...(review.replaces_live ? [['Replaces', 'The version that is live now']] : []),
				...(review.custom_code ? [['Custom code', 'This page runs code that Huf did not write. Check it in Builder first']] : [])],
			confirmed: (r) => ['published_verified', 'published_unverified'].includes(r.status),
			success: (r) => (r.status === 'published_unverified'
				? `Published, but NOT verified. ${r.verification_error || ''} Open the page to check it, or unpublish it in Builder.`
				: `Published at /${r.route}. The page renders without errors.`),
			link: (r) => {
				const live = safeRoute(`/${r.route}`);
				return live ? { href: live, label: 'Open the live page' } : { href: safeRoute(r.editor_url), label: 'Open in Builder' };
			},
		},
		studio_app_draft_create: {
			rows: ({ blueprint = {} }) => [
				['Studio app', (blueprint.app || blueprint).title],
				['Preview route', `/dev/${(blueprint.app || blueprint).slug}`],
				...(blueprint.pages || []).flatMap((page) => [
					[page.route && page.route !== '/' ? `${page.title} · ${page.route}` : page.title, page.intro],
					...(page.sections || []).map((section) => [section.heading, section.body]),
					...(page.layout || []).map((block) => [block.text || block.label || block.binding, '']),
				]),
			],
			confirmed: (result) => result.status === 'draft_created',
			success: () => 'Studio draft saved. Nothing is published yet, and only Studio editors can open the preview. Open the page in Studio and review a publish so role users can open the app.',
			link: (result) => ({ href: safeRoute(result.preview_url), label: 'Open Studio preview' }),
		},
		app_blueprint_create: {
			sections: ({ blueprint = {} }) => appBlueprintSections(blueprint),
			technicalRows: ({ blueprint = {} }) => [
				...(blueprint.doctypes || []).flatMap((doctype) => (doctype.fields || []).map((field) => [
					`${safeRecordText(doctype.name)} · ${safeRecordText(field.label || titleCase(field.fieldname))}`,
					[`Field name: ${safeRecordText(field.fieldname)}`, `Type: ${safeRecordText(field.fieldtype)}`, field.required ? 'Required' : 'Optional',
						field.in_list_view ? 'Shown in list' : '', field.options ? `Options: ${safeRecordText(field.options)}` : '',
						field.default !== undefined ? `Default: ${safeRecordText(field.default)}` : ''].filter(Boolean).join(' · '),
				])),
				...(blueprint.reports || []).map((report) => [
					`${safeRecordText(report.name || 'Report')} technical setup`,
					[`Source: ${safeRecordText(report.doctype)}`, `Column field names: ${(report.columns || []).map(safeRecordText).join(', ')}`,
						...(report.filters || []).map((row) => Array.isArray(row) && row.length === 3
							? `Filter field ${safeRecordText(row[0])} · operator ${safeRecordText(row[1])} · value ${safeRecordText(Array.isArray(row[2]) ? row[2].join(', ') : row[2])}`
							: 'Filter condition unavailable')].join(' · '),
				]),
			],
			confirmed: (result) => result.status === 'created' || (result.status === 'queued' && typeof result.build_id === 'string'),
			success: (result) => (result.status === 'queued' ? 'Building your app…' : 'Forms, lists, reports and workspace created.'),
			link: (result) => (result.status === 'queued' ? undefined : { href: safeRoute(result.route), label: 'Open workspace' }),
		},
		studio_draft_text: {
			rows: (review, result) => [['Page', result.artifact?.fields?.target?.docname || ''], ['Before', review.before_text], ['After', review.after_text]],
			confirmed: (r) => r.draft_only === true,
			success: () => 'Draft saved. Nothing is published yet.',
		},
		studio_draft_patch: {
			rows: (review, result) => [
				['Page', result.artifact?.fields?.target?.docname || review.page_name || ''],
				...(Array.isArray(review.diff) ? review.diff : []).slice(0, 12)
					.map((change, index) => [safeRecordText(change.path || change.block || change.resource_name || `Change ${index + 1}`),
						safeRecordText(change.after !== undefined ? `${change.before ?? ''} → ${change.after}` : (change.summary || change.op || ''))]),
				...(Array.isArray(review.diff) && review.diff.length > 12 ? [['More', `+${review.diff.length - 12} more`]] : []),
				...(Array.isArray(result.confirm?.payload?.action?.args?.ops)
					? [['Edits', `${result.confirm.payload.action.args.ops.length} change${result.confirm.payload.action.args.ops.length === 1 ? '' : 's'}`]] : []),
			],
			confirmed: (r) => r.draft_only === true,
			success: (r) => `Draft updated (${r.changes ?? 0} change${r.changes === 1 ? '' : 's'}). Nothing is published yet.`,
		},
		studio_publish_page: {
			rows: (review) => [['Publishes', review.page_name || review.title || 'the saved draft'],
				['Reviewed revision', review.reviewed_revision]],
			confirmed: (r) => ['published_verified', 'published_unverified'].includes(r.status),
			success: (r) => (r.status === 'published_unverified'
				? `Published, but NOT verified. The page is saved as live (${r.live_visibility === 'guests' ? 'visible to guests' : 'signed-in users'}). ${r.verification_error || ''} ${r.remediation || ''}`
				: `Published and verified live at ${r.served?.route || 'its route'}.`),
			link: (r) => (r.status === 'published_unverified' ? { href: safeRoute(`/${r.app_route}${r.page_route}`), label: 'Check the page' } : r.served?.route ? { href: safeRoute(r.served.route), label: 'Open the live page' } : null),
		},
		web_page_create: {
			rows: (review) => [['Title', review.title], ['Route', `/${review.route}`],
				['Visible to', review.published ? 'Anyone who can open the website' : 'Nobody until it is published'],
				...Object.entries(review.values || {}).map(([key, value]) => [titleCase(key), String(value)])],
			confirmed: (r) => ['created_published', 'created_unpublished'].includes(r.status),
			success: (r) => (r.published ? `Web Page ${r.page_name} created and published.` : `Web Page ${r.page_name} created and left unpublished.`),
			link: (r) => (r.published ? { href: safeRoute(`/${r.route}`), label: 'Open the Web Page' } : null),
		},
		report_builder_save: {
			rows: (review) => [['Report', review.report_name], ['Source', review.ref_doctype],
				['Columns', (review.fields || []).join(', ')], ['Rows per page', String(review.page_length)]],
			confirmed: (r) => r.status === 'saved',
			success: (r) => `Report ${r.report_name} saved.`,
		},
		desk_page_register: {
			rows: (review) => [['Route', review.route], ['Module', review.module], ['Island', review.island],
				['Visible to roles', (review.roles || []).join(', ')]],
			confirmed: (r) => r.status === 'registered_verified',
			success: (r) => `Desk page registered at ${r.route}.`,
			link: (r) => ({ href: safeRoute(r.route), label: 'Open the Desk page' }),
		},
	};

	function addEntry(node) {
		chat.log.append(node);
		if (chat.empty) chat.empty.hidden = true;
		node.scrollIntoView?.({ block: 'nearest' });
		return node;
	}

	// One review card in the conversation. Apply posts the confirm payload the tool returned.
	function inlineCard(result, prompt) {
		const spec = INLINE[result.kind];
		const confirmation = result.confirm;
		if (!spec || !result.approval_id || !confirmation?.method || !confirmation.payload) return null;
		const reviewedForm = chat.turnContext?.form ?? window.cur_frm ?? null;
		const reviewedContext = chat.turnContext?.context ?? currentContext();
		const reviewedRoute = chat.turnContext?.route ?? (frappe.get_route?.() || []).map(String).join('/');
		function formState() {
			const form = window.cur_frm;
			const route = (frappe.get_route?.() || []).map(String).join('/');
			const context = currentContext();
			const sameTarget = form === reviewedForm && route === reviewedRoute && context && reviewedContext
				&& ['site', 'user', 'route', 'doctype', 'docname'].every((key) => context[key] === reviewedContext[key]);
			const sameRevision = sameTarget && context.modified === reviewedContext.modified;
			return { form, context, sameTarget, sameRevision, dirty: Boolean(form?.is_dirty?.()) };
		}
		function guardForm(requireRevision = true) {
			const state = formState();
			if (!state.sameTarget) return 'This form changed. Return to the reviewed record to continue.';
			if (requireRevision && !state.sameRevision) return 'This record changed after the review. Use Review again to check the latest version.';
			if (state.dirty) return 'Save or discard your form edits before continuing.';
			return '';
		}
		const card = element('section', 'huf-deskai-publish huf-deskai-action huf-deskai-inline-card');
		card.dataset.kind = result.kind;
		const heading = element('h3', '', KIND_HEADING[result.kind] || 'Proposed change');
		if (spec.sections) {
			const details = element('div', 'huf-deskai-blueprint-sections');
			for (const [title, rows] of spec.sections(result.review || {}, result)) {
				const group = element('section', 'huf-deskai-review-group');
				group.append(element('h4', '', title));
				appendDefinitionList(group, rows);
				details.append(group);
			}
			const technicalRows = spec.technicalRows?.(result.review || {}, result) || [];
			if (technicalRows.length) {
				const technical = element('details', 'huf-deskai-read');
				technical.append(element('summary', '', 'Show technical details'));
				appendDefinitionList(technical, technicalRows);
				details.append(technical);
			}
			card.append(heading, details);
		} else {
			const details = element('dl', 'huf-deskai-diff');
			for (const [label, value] of spec.rows(result.review || {}, result).filter(hasRowContent)) {
				details.append(element('dt', '', label), element('dd', '', String(value ?? '')));
			}
			card.append(heading, details);
		}
		const qualityFindings = Array.isArray(result.review?.quality?.findings) ? result.review.quality.findings : [];
		if (qualityFindings.length) {
			const quality = element('section', 'huf-deskai-review-group huf-deskai-quality');
			quality.append(element('h4', '', 'Quality'));
			appendDefinitionList(quality, qualityFindings.slice(0, 12).map((f) => [
				safeRecordText(f.where || f.check), `${safeRecordText(f.message)}${f.fix ? ` Fix: ${safeRecordText(f.fix)}` : ''}`]));
			card.append(quality);
		}
		const note = element('p', 'huf-deskai-review-note');
		note.hidden = true;
		const expiry = element('p', 'huf-deskai-review-note huf-deskai-expiry');
		expiry.setAttribute('role', 'timer');
		expiry.setAttribute('aria-live', 'off'); // a ticking countdown must not be read out every second
		const apply = actionButton(typeof KIND_CONFIRM[result.kind] === 'function'
			? KIND_CONFIRM[result.kind](result.review || {}) : KIND_CONFIRM[result.kind]);
		apply.classList.add('huf-deskai-apply');
		const again = actionButton('Review again');
		again.hidden = true;
		const error = element('p', 'huf-deskai-publish-error');
		error.setAttribute('role', 'alert');
		const status = element('p', 'huf-deskai-status', `Nothing is changed until you press "${apply.textContent}".`);
		status.setAttribute('role', 'status');
		const linkSlot = element('div');
		const actions = element('div', 'huf-deskai-draft-actions huf-deskai-publish-actions');
		actions.append(apply, again);
		card.append(note, expiry, error, actions, status, linkSlot);
		let pending = false;
		let used = false;
		let reviewedExpiresAt = ['app_blueprint_create', 'studio_app_draft_create'].includes(result.kind)
			? Number(result.review?.expires_at) || 0 : null;
		if (reviewedExpiresAt !== null) confirmation.payload = {
			...confirmation.payload, reviewed_expires_at: reviewedExpiresAt,
		};
		function remainingSeconds() {
			return reviewedExpiresAt === null ? null
				: Math.max(0, Math.ceil((reviewedExpiresAt * 1000 - Date.now()) / 1000));
		}
		function showExpiry() {
			const remaining = remainingSeconds();
			if (remaining === null) return;
			if (remaining > 0) {
				expiry.replaceChildren(icon('clock'), ` Approval expires in ${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, '0')}.`);
				return;
			}
			expiry.replaceChildren(icon('alert-triangle'), ' Expired: approval has expired. Review again to renew it.');
			expiry.setAttribute('role', 'status');
			apply.disabled = true;
			again.hidden = false;
		}
		if (reviewedExpiresAt !== null) {
			showExpiry();
			const countdown = window.setInterval(() => {
				if (!card.isConnected) return window.clearInterval(countdown);
				showExpiry();
			}, 1000);
			card.addEventListener('deskai:applied', () => { window.clearInterval(countdown); expiry.remove(); }, { once: true });
		}
		apply.addEventListener('click', async () => {
			if (pending || used) return;
			if (remainingSeconds() !== null && remainingSeconds() <= 0) {
				error.textContent = 'approval has expired';
				showExpiry();
				return;
			}
			const guard = guardForm();
			if (guard) {
				error.textContent = guard;
				const state = formState();
				if (state.sameTarget && !state.sameRevision) again.hidden = false;
				return;
			}
			pending = apply.disabled = true;
			error.textContent = '';
			status.textContent = 'Applying…';
			try {
				const outcome = await call(confirmation.method, { payload: confirmation.payload });
				if (outcome?.version !== 1 || !spec.confirmed(outcome)) throw new Error('Unexpected confirmation');
				used = true;
				card.dispatchEvent(new Event('deskai:applied'));
				apply.hidden = again.hidden = actions.hidden = true;
				status.className = 'huf-deskai-note huf-deskai-note--success';
				status.replaceChildren(icon('check-circle'), element('div', '', ''));
				status.lastChild.append(element('strong', '', 'Applied'), element('span', '', spec.success(outcome)));
				card.classList.add('is-applied');
				const link = spec.link?.(outcome);
				note.remove();
				const built = outcome.status === 'queued' ? null : resultCard({ status: 'Completed', title: KIND_DONE[result.kind] || 'Change applied', summary: spec.success(outcome), artefacts: studioResultItems(outcome) });
				if (built && studioResultItems(outcome).length) {
					// One block shows the outcome: the result card carries the Applied summary itself.
					status.hidden = true;
					linkSlot.replaceChildren(built);
				} else if (link?.href) {
					const anchor = element('a', 'huf-deskai-studio-link', link.label);
					anchor.href = link.href;
					anchor.target = '_blank';
					anchor.rel = 'noopener';
					linkSlot.replaceChildren(anchor);
				}
				if (outcome.status === 'queued') {
					trackBuild(outcome.build_id, { status, error, linkSlot, alive: () => card.isConnected, failureMessage: (failure) => failure.serverMessage || 'The build status could not be read.' });
				} else showBuilt(card, linkSlot, confirmation.payload?.approval_id);
			} catch (failure) {
				// The reviewed details stay beside the error; renewal never applies the blueprint.
				const stale = failure.exceptionType === 'TimestampMismatchError';
				used = true;
				apply.hidden = true;
				again.hidden = actions.hidden = false;
				note.hidden = false;
				note.textContent = result.kind === 'app_blueprint_create'
					? 'App creation did not complete. Check which records were created before trying again.'
					: 'Not applied. The review above is kept.';
				error.textContent = stale
					? 'This document changed on the server. Save or discard any edits, then refresh the form before reviewing again.'
					: failure.serverMessage || 'The change could not be applied. Use Review again to try once more.';
				if (result.kind === 'app_blueprint_create' && /approval has expired/i.test(error.textContent)) {
					expiry.textContent = 'Approval has expired. Review again to renew it.';
				}
				status.textContent = '';
			} finally {
				pending = false;
				apply.disabled = false;
			}
		});
		again.addEventListener('click', async () => {
			if (chat.busy) return;
			const guard = guardForm(false);
			if (guard) { error.textContent = guard; return; }
			if (result.kind === 'app_blueprint_create') {
				if (pending) return;
				pending = apply.disabled = again.disabled = true;
				error.textContent = '';
				status.textContent = 'Reviewing the same blueprint against current policy…';
				try {
					const method = confirmation.method.replace('.confirm_app_blueprint', '.renew_app_blueprint');
					const renewed = await call(method, { payload: confirmation.payload });
					if (renewed?.version !== 1 || renewed.approval_id !== result.approval_id) throw new Error('Unexpected renewal');
					reviewedExpiresAt = Number(renewed.expires_at) || 0;
					confirmation.payload = { ...confirmation.payload, approval_id: renewed.approval_id, reviewed_expires_at: reviewedExpiresAt };
					used = false;
					apply.hidden = false;
					again.hidden = true;
					status.textContent = 'Reviewed again. Nothing is changed until you press Create app.';
					showExpiry();
				} catch (failure) {
					error.textContent = failure.serverMessage || 'The blueprint could not be renewed. It was not applied.';
					status.textContent = '';
				} finally {
					pending = false;
					apply.disabled = remainingSeconds() <= 0;
					again.disabled = false;
				}
				return;
			}
			chatSend(prompt || 'Review the same change again against the latest version.');
		});
		return card;
	}

	// Past-tense result headings for the auto-applied notice (the card headings are imperative).
	const KIND_DONE = {
		studio_app_draft_create: 'Studio draft created',
		app_blueprint_create: 'Desk app created',
		studio_draft_text: 'Studio text changed', studio_draft_patch: 'Studio draft edited', studio_publish_page: 'Studio page published',
		web_page_create: 'Web Page created', report_builder_save: 'Report saved',
		desk_page_register: 'Desk page registered',
		builder_page_draft_create: 'Website page draft created', builder_draft_patch: 'Website page draft edited', builder_publish_page: 'Website page published',
	};
	function studioPageLink(outcome) {
		const ids = [outcome?.app_name, outcome?.page_name];
		if (!ids.every((id) => typeof id === 'string' && id && id !== '.' && id !== '..')) return null;
		return { href: '/studio/app/' + ids.map(encodeURIComponent).join('/'), label: 'Open in Studio' };
	}
	function resultLink(spec, kind, outcome) {
		let link = null;
		try { link = spec?.link?.(outcome); } catch { link = null; }
		if (link?.href) return link;
		return kind.startsWith('studio_draft_') ? studioPageLink(outcome) : null;
	}

	// Auto-approved actions (approval mode auto/full) arrive already applied: show a notice that says
	// which mode applied it and links to the result. Undo only where the server says an undo exists (a
	// publish, through its own review, or a draft edit, which is put back at once because it is
	// reversible). The server refuses a draft undo when the draft changed since the edit.
	function autoAppliedNotice(result) {
		const spec = INLINE[result.kind];
		// No role="status": the chat log is already a polite live region and announces additions once.
		const notice = element('div', 'huf-deskai-chip huf-deskai-auto-applied');
		notice.dataset.kind = result.kind;
		const outcome = result.outcome || {};
		let message = '';
		try { message = spec?.success ? spec.success(outcome) : ''; } catch { message = ''; }
		const modeName = MODE_TEXT[result.approval_mode]?.label;
		const lead = modeName ? `Applied by your ${MODE_TERM_LOWER} (${modeName})` : 'Applied automatically';
		const text = element('span', 'huf-deskai-auto-text', '');
		const summary = () => text.replaceChildren(element('strong', '', `${lead}: ${KIND_DONE[result.kind] || 'Change made'}.`), ` ${safeRecordText(message)}`);
		summary();
		notice.append(text);
		const link = resultLink(spec, result.kind, outcome);
		const built = studioResultItems(outcome).length
			? resultCard({ status: 'Completed', title: KIND_DONE[result.kind] || 'Change applied', artefacts: studioResultItems(outcome) }) : null;
		if (built) {
			notice.classList.add('has-result-card');
			notice.append(built);
		} else if (link?.href) {
			const anchor = element('a', 'huf-deskai-studio-link', link.label);
			anchor.href = link.href;
			anchor.target = '_blank';
			anchor.rel = 'noopener';
			notice.append(anchor);
		}
		const undoInfo = result.undo;
		if (undoInfo?.kind === DRAFT_UNDO_ACTION && undoInfo.source_approval_id) {
			const undo = actionButton('Undo');
			undo.classList.add('huf-deskai-undo');
			undo.setAttribute('aria-label', 'Undo this draft edit');
			undo.addEventListener('click', async () => {
				undo.hidden = true;
				text.textContent = 'Undoing…';
				notice.setAttribute('aria-busy', 'true');
				try {
					await call(DRAFT_UNDO_METHOD, { approval_id: undoInfo.source_approval_id });
					text.textContent = 'Undone: the draft is back to how it was before this edit.';
					notice.dataset.undone = 'true';
				} catch (failure) {
					const reason = failure?.serverMessage || 'The edit could not be undone.';
					text.textContent = reason;
					// Once the draft has changed or the undo was used, the button would only fail again.
					undo.hidden = /no longer safe|already undone/i.test(reason);
				}
				notice.removeAttribute('aria-busy');
			});
			notice.append(undo);
		}
		if (undoInfo?.kind === RESTORE_ACTION && undoInfo.source_approval_id) {
			const undo = actionButton('Undo');
			undo.classList.add('huf-deskai-undo');
			undo.setAttribute('aria-label', 'Undo this publish by restoring the previous revision');
			const clearRestore = () => notice.querySelectorAll('.huf-deskai-restore-action').forEach((node) => node.remove());
			const idle = () => { notice.removeAttribute('aria-busy'); undo.hidden = false; };
			const fail = (failure) => {
				clearRestore();
				text.textContent = failure?.serverMessage || 'The restore could not be completed.';
				idle();
			};
			undo.addEventListener('click', async () => {
				undo.hidden = true;
				text.textContent = 'Preparing restore…';
				notice.setAttribute('aria-busy', 'true');
				try {
					const open = currentContext();
					if (!open || open.docname !== outcome.page_name) {
						fail({ serverMessage: 'To undo this publish, open the Studio page it belongs to.' });
						const where = studioPageLink(outcome);
						if (where) {
							const anchor = element('a', 'huf-deskai-studio-link huf-deskai-restore-action', where.label);
							anchor.href = where.href; anchor.target = '_blank'; anchor.rel = 'noopener';
							notice.append(anchor);
						}
						return;
					}
					const context = { ...open, modified: outcome.stored_revision };
					const payload = { version: 1, context, action: { version: 1, kind: RESTORE_ACTION,
						target: { doctype: context.doctype, docname: context.docname }, context_id: context.context_id,
						expected_revision: context.modified, idempotency_key: contextId(),
						args: { app_name: outcome.app_name, source_approval_id: undoInfo.source_approval_id } } };
					const proposed = await call(STUDIO_API_RESTORE + '.propose_studio_restore', { payload });
					if (proposed?.version !== 1 || !proposed.approval_id) throw new Error('Unexpected restore proposal');
					// Restoring is destructive: it always gets its own explicit confirmation, and can be cancelled.
					const confirm = actionButton('Confirm restore');
					const cancel = actionButton('Cancel');
					for (const node of [confirm, cancel]) node.classList.add('huf-deskai-restore-action');
					text.textContent = `Restore the previous revision at /${proposed.app_route}${proposed.page_route}?`;
					notice.removeAttribute('aria-busy');
					notice.append(confirm, cancel);
					cancel.addEventListener('click', () => { clearRestore(); summary(); idle(); undo.focus?.(); });
					confirm.addEventListener('click', async () => {
						confirm.disabled = true;
						cancel.disabled = true;
						confirm.textContent = 'Restoring…';
						notice.setAttribute('aria-busy', 'true');
						try {
							const restored = await call(STUDIO_API_RESTORE + '.confirm_studio_restore', { payload: { ...payload, approval_id: proposed.approval_id } });
							clearRestore();
							text.textContent = restored?.status === 'restored_verified' ? 'Reverted: previous revision restored.' : 'Restored, but not verified. Check the page.';
							notice.removeAttribute('aria-busy');
						} catch (failure) { fail(failure); }
					});
				} catch (failure) { fail(failure); }
			});
			notice.append(undo);
		}
		return notice;
	}

	function readChip(tool, result) {
		const names = { deskai_get_context: 'Read the open record', deskai_list_web_templates: 'Read Web Templates' };
		const details = element('details', 'huf-deskai-read');
		const doc = result.record?.docname || result.record?.name || result.context?.docname;
		details.append(element('summary', '', names[tool] + (doc ? `: ${doc}` : '')));
		if (result.templates) {
			const summary = result.templates.map((t) => `${safeRecordText(t.name || t.template)}: ${(t.fields || []).map((f) => safeRecordText(f.fieldname)).join(', ')}`).join('\n');
			details.append(element('pre', 'huf-deskai-read-body', summary));
		} else {
			const record = result.record || result.outline;
			const rows = safeRecordRows(record);
			const body = element('div', 'huf-deskai-read-body');
			if (record?.title) body.append(element('p', '', safeRecordText(record.title)));
			if (rows.length) appendDefinitionList(body, rows);
			else body.append(element('p', '', 'Record summary is unavailable.'));
			if (record?.truncated) body.append(element('p', '', 'Some record fields were omitted from this summary.'));
			details.append(body);
		}
		return details;
	}

	// ---- navigate: route, filters and sort, with a visible chip and undo ------------------
	function applyNavigation(fields) {
		const form = fields.view === 'form';
		const previous = { route: [...(frappe.get_route?.() || [])], list: null };
		const settings = frappe.model?.user_settings;
		if (!form && settings) {
			// Desk keeps a list's filters and sort in user settings: snapshot both so Undo restores both.
			previous.list = { doctype: fields.doctype, value: { ...(settings[fields.doctype]?.List || {}) } };
			// Sort is written first, then the route; the list saves the route's filters itself.
			if (fields.sort) settings.save?.(fields.doctype, 'List', { sort_by: fields.sort.field, sort_order: fields.sort.order });
		}
		if (form) frappe.set_route('Form', fields.doctype, fields.docname);
		else {
			frappe.route_options = { ...(fields.route_options || {}) };
			frappe.set_route('List', fields.doctype, 'List');
		}
		return previous;
	}

	function undoNavigation(previous) {
		if (previous.list) {
			const { doctype, value } = previous.list;
			frappe.model?.user_settings?.save?.(doctype, 'List', {
				filters: value.filters ?? [], sort_by: value.sort_by ?? null, sort_order: value.sort_order ?? null,
			});
		}
		frappe.route_options = null;
		if (previous.route.length) frappe.set_route(...previous.route);
	}

	function navigationChip(fields, summary) {
		const label = typeof summary === 'string' && summary ? summary : fields.view === 'form' ? `${fields.doctype} ${fields.docname}`
			: `${fields.doctype} list${Object.keys(fields.route_options || {}).length
				? ` filtered by ${Object.entries(fields.route_options).map(([k, v]) => `${k} ${Array.isArray(v) ? v.join(' ') : '= ' + v}`).join(', ')}` : ''}${fields.sort
				? `, sorted by ${fields.sort.field} ${fields.sort.order}` : ''}`;
		const chip = element('div', 'huf-deskai-chip');
		chip.setAttribute('role', 'status');
		const text = element('span', '', `Opened ${label}`);
		const undo = actionButton('Undo');
		undo.classList.add('huf-deskai-undo');
		undo.setAttribute('aria-label', 'Undo this navigation');
		chip.append(text, undo);
		const previous = applyNavigation(fields);
		undo.addEventListener('click', () => {
			undoNavigation(previous);
			text.textContent = `Reverted: ${label} closed`;
			undo.hidden = true;
		});
		return chip;
	}

	function renderToolCall(row) {
		const result = parseResult(row.tool_result);
		if (!result) return null;
		if (result.status === 'error') return element('p', 'huf-deskai-publish-error', result.error || 'The assistant could not do that.');
		if (result.status === 'confirmation_required' && result.pending_action?.id) return pendingActionCard(result);
		if (result.status === 'auto_applied') return autoAppliedNotice(result);
		if (result.status === 'plan_proposed') return showPlan(result);
		if (result.status === 'proposed' && result.auto_approval?.applied === false) {
			const card = inlineCard(result, chat.history[chat.history.length - 1]);
			// A plain info note, not the sticky danger-edged review note: the change is fine, it just needs a click.
			const reason = safeRecordText(result.auto_approval.reason).replace(/\s+/g, ' ').trim().replace(/\.$/, '').slice(0, 160);
			card?.prepend(element('p', 'huf-deskai-info-note', reason ? `Needs your approval: ${reason}.` : 'Needs your approval.'));
			return card;
		}
		if (result.status === 'proposed') return inlineCard(result, chat.history[chat.history.length - 1]);
		if (result.status === 'navigate' && result.artifact?.kind === 'navigate') return navigationChip(result.artifact.fields, result.summary);
		if (row.tool === 'deskai_get_context' || row.tool === 'deskai_list_web_templates') return readChip(row.tool, result);
		return null;
	}

	function chatTurnIsCurrent(token, turnContext) {
		if (token !== chat.token || turnContext !== chat.turnContext) return false;
		const route = (frappe.get_route?.() || []).map(String).join('/');
		if (route !== turnContext.route) return false;
		return !turnContext.context || sameContext(turnContext.context, currentContext());
	}

	function chatToolCallList(runId) {
		return call('frappe.client.get_list', {
			doctype: 'Agent Tool Call', fields: ['name', 'tool', 'tool_result', 'status', 'creation'],
			filters: { agent_run: runId }, order_by: 'creation asc', limit_page_length: 50,
		});
	}

	function renderChatToolCalls(calls) {
		for (const row of calls || []) {
			if (chat.seen.has(row.name) || !row.tool_result) continue;
			chat.seen.add(row.name);
			const node = renderToolCall(row);
			if (node) {
				addEntry(node);
				if (node.classList.contains('huf-deskai-inline-card')) {
					chat.cardThisTurn = true;
					if (!chat.firstCard?.isConnected || !chat.firstCard.dataset.turn || chat.firstCard.dataset.turn !== String(chat.token)) { node.dataset.turn = String(chat.token); chat.firstCard = node; }
					document.querySelectorAll(`#${ROOT_ID} [data-deskai-context]`).forEach((area) => { area.hidden = true; });
				}
			}
		}
	}

	async function chatPoll(runId, token, turnContext, softTimeoutMs = CHAT_SOFT_TIMEOUT_MS) {
		const started = Date.now();
		while (chatTurnIsCurrent(token, turnContext)) {
			const [calls, runs] = await Promise.all([
				chatToolCallList(runId),
				call('frappe.client.get_list', {
					doctype: 'Agent Run', fields: ['name', 'status', 'response', 'error_message'],
					filters: { name: runId }, limit_page_length: 1,
				}),
			]);
			if (!chatTurnIsCurrent(token, turnContext)) return { stale: true };
			renderChatToolCalls(calls);
			const run = runs?.[0];
			const ended = run?.name === runId && ['Success', 'Failed'].includes(run.status);
			chat.activity?.applyPolled(calls, ended ? run : null);
			if (!ended && !chat.activity?.isLive?.()) void window.hufDeskaiSteer?.pollApplied?.(runId);
			if (ended) {
				const finalCalls = await chatToolCallList(runId);
				if (!chatTurnIsCurrent(token, turnContext)) return { stale: true };
				renderChatToolCalls(finalCalls);
				chat.activity?.applyPolled(finalCalls, run);
				return { run };
			}
			if (Date.now() - started >= softTimeoutMs) return { timedOut: true };
			await new Promise((resolve) => setTimeout(resolve, chat.activity?.pollMs?.() || chat.pollMs));
			if (!chatTurnIsCurrent(token, turnContext)) return { stale: true };
		}
		return { stale: true };
	}

	function chatResumeButton(runId, token, turnContext, message = 'This request is still running. You can keep waiting without sending it again.') {
		const row = element('div', 'huf-deskai-chat-resume');
		row.append(element('p', 'huf-deskai-status', message));
		const resume = actionButton('Continue waiting');
		resume.addEventListener('click', () => {
			if (!chatTurnIsCurrent(token, turnContext) || chat.busy) return;
			chat.busy = true;
			chat.view?.sync();
			row.remove();
			const waiting = addEntry(workingStatus());
			void chatFinishRun(runId, token, turnContext, waiting);
		});
		row.append(resume);
		return row;
	}

	// The one-line proposal text, plus the Studio next-step note when the reply carries it.
	function proposalLine(response) {
		const base = 'Proposal ready: review and apply below.';
		const note = /You asked for a web app in Studio\.[\s\S]*$/.exec(String(response || '').replace(/\*\*/g, ''));
		return note ? `${base} ${note[0].trim()}` : base;
	}

	// The run's own error text, only when it reads like a short user-facing sentence (never a traceback or markup).
	// ST2-3: setup failures (no key, no model, chat off) become a next step with a link; mirrors huf/ai/deskai/setup_help.py.
	const SETUP_ROUTE = /^\/app\/[a-z0-9][a-z0-9/_-]{0,120}$/;
	function setupHelp(text) {
		const raw = String(text || '');
		const own = agentDisplayRaw().setup_route;
		const route = (fallback) => (typeof own === 'string' && SETUP_ROUTE.test(own) ? own : fallback);
		const key = raw.match(/Password not found for AI Provider (.+?) api_key/);
		if (key) {
			const name = key[1].replace(/[^\w .@&()-]+/g, '').trim().slice(0, 80);
			return { message: `The AI provider ${name} has no API key saved, so the assistant cannot answer yet. An administrator can add the key.`,
				link: route('/app/ai-provider/' + encodeURIComponent(name)), link_label: 'Add the API key' };
		}
		if (/Agent model is not configured/i.test(raw)) {
			const agent = chat.settings?.default_agent;
			return { message: 'This assistant has no AI model yet, so it cannot answer. An administrator can choose a provider and model for it.',
				link: route(agent ? '/app/agent/' + encodeURIComponent(agent) : '/app/agent'), link_label: 'Choose a model' };
		}
		if (/DeskAI is disabled/i.test(raw)) {
			return { message: 'Desk chat is not switched on for this site. An administrator can turn it on in Huf DeskAI Settings.',
				link: '/app/huf-deskai-settings', link_label: 'Open Huf DeskAI Settings' };
		}
		return null;
	}
	function agentDisplayRaw() { return chat.settings?.agent_display || {}; }
	function setupHelpEntry(help) {
		const box = element('p', 'huf-deskai-publish-error', String(help.message || ''));
		if (typeof help.link === 'string' && SETUP_ROUTE.test(help.link)) {
			const a = element('a', 'huf-deskai-setup-link', String(help.link_label || 'Open settings'));
			a.href = help.link;
			box.append(' ', a);
		}
		return box;
	}
	function runFailureText(run) {
		const text = String(run?.error_message || '').replace(/\s+/g, ' ').trim();
		if (!text || text.length > 300 || /Traceback|File "|<[^>]+>|\bat \S+:\d+|Password not found|\b[A-Z]\w*(?:Error|Exception)\b/.test(text)) return 'The assistant could not finish this request.';
		return text;
	}
	function runFailureEntry(run) {
		const help = setupHelp(run?.error_message);
		return help ? setupHelpEntry(help) : element('p', 'huf-deskai-publish-error', runFailureText(run));
	}

	async function chatFinishRun(runId, token, turnContext, waiting, softTimeoutMs) {
		try {
			const outcome = await chatPoll(runId, token, turnContext, softTimeoutMs);
			if (!chatTurnIsCurrent(token, turnContext)) { stopWorking(waiting); return; } // the chat moved on: release its timers and socket
			stopWorking(waiting);
			if (outcome.timedOut) addEntry(chatResumeButton(runId, token, turnContext));
			else if (outcome.run?.status === 'Failed') addEntry(runFailureEntry(outcome.run));
			else if (outcome.run && chat.cardThisTurn) {
				const line = element('p', 'huf-deskai-voice-turn assistant', proposalLine(outcome.run.response));
				line.prepend(element('strong', '', 'Assistant: '));
				placeAnswer(line);
			} else if (outcome.run?.response) addEntry(assistantMessage(outcome.run.response));
		} catch {
			if (chatTurnIsCurrent(token, turnContext)) {
				stopWorking(waiting);
				addEntry(chatResumeButton(runId, token, turnContext, 'Could not check this request. You can check again without sending it again.'));
			}
		} finally {
			window.hufDeskaiSteer?.runEnded(runId);
			if (chatTurnIsCurrent(token, turnContext)) {
				chat.busy = false;
				chat.runId = null;
				chat.view?.sync();
			}
		}
	}

	// The answer reads before the proposal details it summarises: it goes above this turn's first card.
	function placeAnswer(node) {
		const first = chat.firstCard;
		if (first?.isConnected && first.parentNode === chat.log) {
			first.before(node);
			node.scrollIntoView?.({ block: 'nearest' });
			return node;
		}
		return addEntry(node);
	}

	// An assistant answer: markdown (tables, code, mermaid, Expand) through the render module, plain text
	// without it. Model text is never inserted as HTML.
	function markdownBody(text) {
		const body = element('div', 'huf-deskai-md');
		const value = String(text == null ? '' : text);
		if (window.hufDeskaiRender?.render) void window.hufDeskaiRender.render(body, value);
		else body.textContent = value.replace(/\*\*/g, '');
		return body;
	}
	function assistantMessage(text) {
		const row = element('div', 'huf-deskai-voice-turn assistant huf-deskai-answer');
		row.append(element('strong', 'huf-deskai-answer-label', 'Assistant'), markdownBody(text));
		return row;
	}

	// ---- Steering, plan-first and the plan card ----------------------------------------------

	// One realtime subscription per conversation: guidance_applied and plan_proposed events.
	function chatRealtime(conversationId) {
		if (chat.rt?.id === conversationId) return;
		chat.rt?.off();
		chat.rt = null;
		const realtime = window.frappe?.realtime;
		if (!conversationId || typeof realtime?.on !== 'function') return;
		const eventName = `conversation:${conversationId}`;
		const handler = (data) => {
			let event = data;
			if (typeof data === 'string') { try { event = JSON.parse(data); } catch { return; } }
			if (!event || typeof event !== 'object') return;
			window.hufDeskaiSteer?.handleEvent(event);
			if (event.type === 'plan_proposed') {
				const node = showPlan(event);
				if (node) addEntry(node);
			}
		};
		try { realtime.on(eventName, handler); } catch { return; }
		chat.rt = { id: conversationId, off: () => { try { realtime.off?.(eventName, handler); } catch { /* already detached */ } } };
	}

	// A plan card is waiting for a decision (or plan-first is on and no plan exists yet).
	const planPending = () => !!(chat.planFirst || (chat.planCard?.isConnected && !chat.planCard.dataset.decided));
	// An approved plan is one-shot: the server's plan_first flag never turns the switch back on.
	const planFirstOf = (state) => (state?.status === 'approved' ? false : !!state?.plan_first);

	// Decide the plan-first gate for this turn. A visible toggle (or detection of "plan first" in the
	// prompt) makes the server refuse every write until a plan is approved.
	async function syncPlanGate(prompt, approving) {
		const steer = window.hufDeskaiSteer;
		if (!steer || !chat.conversationId) return;
		const conversation = chat.conversationId;
		const want = chat.planFirst;
		if (approving) return; // the approved plan is already stored server-side; this turn only says go ahead
		try {
			let state = await steer.loadPlan(conversation);
			if (want && state.status === 'off') state = await steer.setPlanFirst(conversation, true);
			else if (want && state.status === 'approved') state = await steer.setPlanFirst(conversation, true);
			else if (!want && (state.status === 'needed' || state.status === 'proposed')) state = await steer.setPlanFirst(conversation, false);
			if (!(want && (state.status === 'needed' || state.status === 'proposed'))) state = await steer.notePrompt(conversation, prompt);
			chat.planFirst = planFirstOf(state);
		} catch (failure) {
			chat.planFirst = want;
			if (want) throw failure; // never run a plan-first request without its gate
		}
		chat.planView?.sync();
	}

	function guidanceNode(chip) {
		const node = element('div', 'huf-deskai-guidance');
		node.dataset.state = chip.state;
		const stateEl = element('span', 'huf-deskai-guidance-state', '');
		stateEl.setAttribute('role', 'status'); // announces Queued -> Applied / Not sent to screen readers
		stateEl.setAttribute('aria-live', 'polite');
		node.append(element('span', 'huf-deskai-guidance-label', 'Guidance'), element('span', 'huf-deskai-guidance-text', chip.text), stateEl);
		return node;
	}
	function paintGuidance(chip, node) {
		node.dataset.state = chip.state;
		const label = { queued: 'Queued', applied: 'Applied', failed: 'Not sent' }[chip.state] || chip.state;
		const state = node.querySelector('.huf-deskai-guidance-state');
		state.textContent = chip.state === 'failed'
			? `${label}: ${chip.error || 'could not be sent'}. Send it again when ready.` : label;
	}
	function paintAllGuidance() {
		for (const chip of window.hufDeskaiSteer?.getChips() || []) {
			const node = chat.guidanceNodes.get(chip.id);
			if (!node) continue;
			paintGuidance(chip, node);
		}
	}

	// Guidance goes to the running turn; it is applied at its next step, not as a new message.
	function sendGuidance(text) {
		const steer = window.hufDeskaiSteer;
		const runId = chat.runId;
		if (!steer || !runId || !chat.busy || !text.trim()) return false;
		const sending = steer.sendGuidance(runId, text);
		sending.catch(() => {});
		const chips = steer.getChips();
		const chip = chips[chips.length - 1];
		const node = guidanceNode(chip);
		chat.guidanceNodes.set(chip.id, node);
		paintGuidance(chip, node);
		addEntry(node);
		return true;
	}

	function planCardNode(state) {
		const card = element('section', 'huf-deskai-plan');
		card.setAttribute('aria-label', 'Proposed plan');
		const head = element('div', 'huf-deskai-plan-head');
		const title = element('h3', 'huf-deskai-plan-title', 'Proposed plan');
		title.tabIndex = -1;
		head.append(title, element('span', 'huf-deskai-plan-note', 'Nothing is built until you approve.'));
		const body = markdownBody(state.plan);
		const editor = element('textarea', 'huf-deskai-plan-editor');
		editor.setAttribute('aria-label', 'Edit the plan');
		editor.hidden = true;
		const status = element('p', 'huf-deskai-plan-status', '');
		status.setAttribute('role', 'status');
		const actions = element('div', 'huf-deskai-plan-actions');
		const approve = actionButton('Approve');
		approve.classList.add('huf-deskai-plan-approve');
		const edit = actionButton('Edit');
		const reject = actionButton('Reject');
		const save = actionButton('Save changes');
		save.hidden = true;
		const cancel = actionButton('Cancel');
		cancel.hidden = true;
		actions.append(approve, edit, reject, save, cancel);
		const retry = actionButton('Retry');
		retry.classList.add('huf-deskai-plan-retry');
		retry.hidden = true;
		retry.addEventListener('click', () => { void goAhead(); });
		card.append(head, body, editor, actions, status, retry);
		card.dataset.plan = state.plan;
		const steer = () => window.hufDeskaiSteer;
		const busy = (on) => { for (const b of [approve, edit, reject, save, cancel]) b.disabled = on; };
		const decide = (text) => {
			card.dataset.decided = 'true';
			actions.hidden = true;
			editor.hidden = true;
			status.textContent = text;
			chat.planView?.sync();
		};
		const editing = (on) => {
			editor.hidden = !on;
			body.hidden = on;
			save.hidden = cancel.hidden = !on;
			approve.hidden = edit.hidden = reject.hidden = on;
			if (on) { editor.value = card.dataset.plan; editor.focus(); }
		};
		edit.addEventListener('click', () => editing(true));
		cancel.addEventListener('click', () => editing(false));
		save.addEventListener('click', async () => {
			busy(true);
			status.textContent = '';
			try {
				const next = await steer().editPlan(chat.conversationId, editor.value);
				card.dataset.plan = next.plan;
				void window.hufDeskaiRender?.render(body, next.plan);
				editing(false);
				status.textContent = 'Plan updated. Approve it to start building.';
			} catch (failure) { status.textContent = failure?.message || 'The plan could not be saved.'; }
			busy(false);
		});
		approve.addEventListener('click', async () => {
			busy(true);
			status.textContent = '';
			try {
				await steer().approvePlan(chat.conversationId);
			} catch (failure) {
				status.textContent = failure?.message || 'The plan could not be approved.';
				busy(false);
				return;
			}
			decide('Approved. Starting the build…');
			card.classList.add('is-approved');
			// Approval is one-shot: later turns are not gated again unless the switch is turned back on.
			chat.planFirst = false;
			chat.planView?.sync();
			await goAhead();
		});
		// A short turn tells the agent to go ahead; wait out a turn that is still finishing, and never
		// drop the go-ahead silently: if the assistant is still busy, say so and offer Retry.
		async function goAhead() {
			retry.hidden = true;
			for (let i = 0; i < 40 && chat.busy; i += 1) await new Promise((resolve) => setTimeout(resolve, 500));
			if (chat.busy) {
				status.textContent = 'Approved, but the assistant is still busy. Retry to start the build.';
				retry.hidden = false;
				return;
			}
			status.textContent = 'Approved. Starting the build…';
			await chatSend('Plan approved, go ahead', { approving: true });
		}
		reject.addEventListener('click', async () => {
			busy(true);
			try {
				await steer().rejectPlan(chat.conversationId);
				card.classList.add('is-rejected');
				decide('Rejected. Tell the agent what to change and it will propose a new plan.');
			} catch (failure) {
				status.textContent = failure?.message || 'The plan could not be rejected.';
				busy(false);
			}
		});
		return card;
	}

	// One live plan card: a revised plan updates it in place; a decided one is never reopened.
	function showPlan(state, { focus = true } = {}) {
		const text = String(state?.plan || '').trim();
		if (!text) return null;
		const live = chat.planCard;
		if (live?.isConnected && !live.dataset.decided) {
			if (live.dataset.plan !== text) {
				live.dataset.plan = text;
				void window.hufDeskaiRender?.render(live.querySelector('.huf-deskai-md'), text);
			}
			return null;
		}
		if (live?.isConnected && live.dataset.plan === text) return null;
		chat.planCard = planCardNode({ plan: text });
		if (focus) {
			// The card is appended by the caller; move keyboard and screen reader focus to it once it is there.
			const card = chat.planCard;
			window.setTimeout(() => card.isConnected && card.querySelector('.huf-deskai-plan-title')?.focus({ preventScroll: true }), 0);
		}
		chat.planFirst = true;
		chat.planView?.sync();
		return chat.planCard;
	}

	async function showStoredPlan() {
		const steer = window.hufDeskaiSteer;
		if (!steer || !chat.conversationId) return;
		try {
			const state = await steer.loadPlan(chat.conversationId);
			chat.planFirst = planFirstOf(state);
			chat.planView?.sync();
			if (state.status === 'proposed') { const node = showPlan(state, { focus: false }); if (node) addEntry(node); }
		} catch { /* no plan state for this chat */ }
	}

	// Visible, announced in-progress state from the moment of sending. It starts as a plain "Understanding
	// your request" line and, once the conversation exists, becomes the live status bar plus tool timeline.
	function workingStatus() {
		const node = element('div', 'huf-deskai-working');
		const line = element('p', 'huf-deskai-status huf-deskai-working-line');
		line.setAttribute('role', 'status');
		line.setAttribute('aria-live', 'polite');
		const spinner = element('span', 'huf-deskai-spinner');
		spinner.setAttribute('aria-hidden', 'true');
		const elapsed = element('span', 'huf-deskai-elapsed', '0s');
		elapsed.setAttribute('aria-hidden', 'true');
		line.append(spinner, element('span', '', 'Understanding your request\u2026'), elapsed);
		node.append(line);
		const started = Date.now();
		const timer = setInterval(() => {
			if (!node.isConnected) { clearInterval(timer); return; }
			elapsed.textContent = `${Math.floor((Date.now() - started) / 1000)}s`;
		}, 1000);
		node.addEventListener('huf-deskai-done', () => clearInterval(timer));
		return node;
	}

	function attachActivity(waiting, conversationId) {
		if (!window.hufDeskaiActivity?.create || !waiting?.isConnected || waiting._activity) return;
		chat.activity?.stop?.();
		try {
			const activity = window.hufDeskaiActivity.create({ conversationId });
			chat.activity = activity;
			waiting._activity = activity;
			waiting.replaceChildren(activity.statusEl, activity.timelineEl);
		} catch { chat.activity = null; }
	}

	function formatSteps(steps, elapsedMs) {
		const took = window.hufDeskaiActivity?.formatDuration?.(Math.floor(elapsedMs / 1000) * 1000) || '';
		const count = `${steps.length} step${steps.length === 1 ? '' : 's'}`;
		return took ? `${count} \u00b7 ${took === '<1s' ? '<1s' : took}` : count;
	}

	function stopWorking(node) {
		node.dispatchEvent(new Event('huf-deskai-done'));
		const activity = node._activity;
		if (activity) {
			activity.stop();
			if (chat.activity === activity) chat.activity = null;
			// The tool timeline stays in the thread as the record of what the agent did.
			const steps = activity.tracker.calls();
			if (node.isConnected && steps.length) {
				// Collapsed by default: the answer is what the person reads; the steps are one click away.
				activity.timelineEl.classList.add('is-finished');
				const wrap = element('details', 'huf-dsa-finished');
				const total = formatSteps(steps, activity.tracker.elapsedMs());
				wrap.append(element('summary', 'huf-dsa-finished-sum', total), activity.timelineEl);
				node.replaceWith(wrap);
				return;
			}
		}
		node.remove();
	}

	// The newest run already on the conversation before this send (its server-side creation time). The new
	// turn's run is created after it, so discovery filters by creation instead of excluding a capped list of ids.
	async function latestRunCreation(conversationId) {
		try {
			const rows = await call('frappe.client.get_list', { doctype: 'Agent Run', fields: ['name', 'creation'], filters: { conversation: conversationId }, order_by: 'creation desc', limit_page_length: 1 });
			return rows?.[0]?.creation || null;
		} catch { return null; }
	}

	async function discoverRun(conversationId, active, since = null) {
		while (active()) {
			try {
				const filters = { conversation: conversationId, status: ['not in', ['Success', 'Failed', 'Cancelled']] };
				if (since) filters.creation = ['>', since];
				const rows = await call('frappe.client.get_list', { doctype: 'Agent Run', fields: ['name'], filters, order_by: 'creation desc', limit_page_length: 1 });
				if (rows?.[0]?.name) return rows[0].name;
			} catch { /* keep looking until the call itself answers */ }
			await new Promise((resolve) => setTimeout(resolve, 400));
		}
		return null;
	}

	async function chatSend(prompt, { approving = false } = {}) {
		const settings = chat.settings;
		if (chat.busy || !prompt.trim() || !settings?.default_agent) return;
		chat.busy = true;
		chat.view?.sync();
		chat.turnContext = {
			context: currentContext(), form: window.cur_frm || null,
			route: (frappe.get_route?.() || []).map(String).join('/'),
		};
		const turnContext = chat.turnContext;
		chat.history.push(prompt);
		addEntry(element('p', 'huf-deskai-voice-turn you', prompt)).prepend(element('strong', '', 'You: '));
		const token = (chat.token += 1);
		// Cards from earlier turns cannot be acted on while a new turn runs.
		const earlier = [...chat.log.querySelectorAll('.huf-deskai-inline-card, .huf-deskai-chip')];
		earlier.forEach((card) => { card.classList.add('is-stale'); card.setAttribute('aria-hidden', 'true'); });
		const waiting = addEntry(workingStatus());
		chat.cardThisTurn = false;
		chat.firstCard = null;
		chat.runId = null;
		try {
			const context = chatContext();
			// The conversation exists and carries the live Desk route, record and selection before the
			// run starts, so the model's first tool call can already read them (no stamp-after-enqueue race).
			if (!chat.conversationId) {
				const created = await call('frappe.client.insert', { doc: {
					doctype: 'Agent Conversation', title: 'Desk assistant', agent: settings.default_agent,
					session_id: `deskai:${window.frappe?.session?.user}`, channel: 'deskai', is_active: 1,
				} });
				if (!chatTurnIsCurrent(token, turnContext)) return;
				chat.conversationId = created.name;
				saveConversationId(created.name);
				chat.syncedMode = 'ask'; // a new conversation starts on the server default
				chat.modeSynced = chat.mode === 'ask';
			}
			chatRealtime(chat.conversationId);
			attachActivity(waiting, chat.conversationId);
			if (context) {
				await call(CHAT_STAMP, { conversation_id: chat.conversationId, context });
				if (!chatTurnIsCurrent(token, turnContext)) return;
			}
			if (chat.mode && chat.mode !== 'ask') {
				await syncMode();
				if (!chatTurnIsCurrent(token, turnContext)) return;
			}
			await syncPlanGate(prompt, approving);
			if (!chatTurnIsCurrent(token, turnContext)) return;
			// Some agents run inside the request, so the call can return only when the run is over. The run
			// is therefore found by polling the conversation while the call is still in flight; status,
			// timeline and guidance work during the run instead of after it.
			const since = await latestRunCreation(chat.conversationId);
			if (!chatTurnIsCurrent(token, turnContext)) return;
			const sending = call(CHAT_RUN, {
				agent_name: settings.default_agent, prompt, channel_id: 'deskai',
				conversation_id: chat.conversationId, now: false,
			});
			let settled = false;
			sending.then(() => { settled = true; }, () => { settled = true; });
			const found = discoverRun(chat.conversationId, () => !settled && chatTurnIsCurrent(token, turnContext), since);
			const first = await Promise.race([sending.then((queued) => queued.agent_run_id), found]);
			const runId = first || (await sending).agent_run_id;
			sending.catch(() => {}); // a late failure shows up as the run's own Failed status
			window.hufDeskaiPicker?.clear?.();
			if (!chatTurnIsCurrent(token, turnContext)) return;
			chat.runId = runId;
			chat.view?.sync();
			void chatFinishRun(runId, token, turnContext, waiting, CHAT_SOFT_TIMEOUT_MS);
		} catch (failure) {
			if (chatTurnIsCurrent(token, turnContext)) {
				stopWorking(waiting);
				const help = setupHelp(failure.serverMessage);
				addEntry(help ? setupHelpEntry(help) : element('p', 'huf-deskai-publish-error', failure.serverMessage || 'The message could not be sent.'));
			}
		} finally {
			if (chatTurnIsCurrent(token, turnContext)) {
				earlier.forEach((card) => { card.classList.remove('is-stale'); card.removeAttribute('aria-hidden'); });
				// Polling owns the busy state until terminal status or an explicit soft-timeout resume.
				if (!document.querySelector(`#${ROOT_ID} .huf-deskai-working`)) {
					chat.busy = false;
					chat.runId = null;
					chat.view?.sync();
				}
			}
		}
	}

	// First-run guidance: one line, then prompt chips that fill the composer without sending.
	function emptyState(context, input) {
		const kind = context.doctype === 'Studio Page' ? 'studio' : String(context.route || '').startsWith('List/') ? 'list' : 'form';
		const noun = context.doctype || 'page';
		const prompts = {
			form: [`Summarize this ${noun}`, `Draft a change to this ${noun}`, 'What can I do here?'],
			list: [`Show my recent ${noun} records`, `Filter ${noun} to open items`, 'Sort by newest'],
			studio: ['Rewrite the page heading', 'Suggest a clearer intro', 'What would you improve on this page?'],
		}[kind];
		const wrap = element('div', 'huf-deskai-empty');
		wrap.append(element('p', 'huf-deskai-intro', `Ask about this ${kind === 'studio' ? 'Studio page' : noun} or draft a change. Nothing saves until you Apply.`));
		const chips = element('div', 'huf-deskai-prompts');
		chips.setAttribute('role', 'group');
		chips.setAttribute('aria-label', 'Suggested prompts');
		for (const text of prompts) {
			const chip = actionButton(text);
			chip.className = 'huf-deskai-prompt';
			chip.addEventListener('click', () => { input.value = text; input.dispatchEvent(new Event('input')); input.focus(); });
			chips.append(chip);
		}
		wrap.append(chips);
		return wrap;
	}

	// Approval mode picker (ask / auto / full). The choice is only a request: the server clamps it to
	// the site ceiling on every use, so the chip always shows what the server reports, never a guess.
	// Every user-visible mode word comes from MODE_TERM / MODE_TEXT (the internal values stay
	// ask / auto / full), so renaming a mode is a one-line change here.
	const MODE_ORDER = ['ask', 'auto', 'full'];
	const MODE_TERM = 'Approval mode';
	const MODE_TERM_LOWER = 'approval mode';
	const MODE_TEXT = {
		ask: { short: 'Ask', label: 'Ask every time', help: 'Every change shows an approval card.' },
		auto: { short: 'Auto drafts', label: 'Auto-apply drafts', help: 'Reversible changes (drafts, edits) apply automatically. Everything else still asks.' },
		full: { short: 'Auto all', label: 'Auto-apply drafts and publishing', help: 'Reversible and risky changes (including publishing) apply automatically. Destructive ones still ask.' },
	};
	const MODE_LOCKED = 'Turned off by your admin.';
	const MODE_STAMP = 'huf.ai.deskai.modes.approval_modes.set_conversation_mode';
	const MODE_READ = 'huf.ai.deskai.modes.approval_modes.get_conversation_mode';
	const SHIELD = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/></svg>';
	const CHEVRON = '<svg class="huf-deskai-mode-caret" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
	const modeLocked = (mode) => MODE_ORDER.indexOf(mode) > MODE_ORDER.indexOf(chat.ceiling);
	// The chip sits in the composer toolbar, before the Send button.
	function modePlace(bar, wrap) {
		const send = bar.querySelector('.huf-deskai-send');
		if (send) send.before(wrap); else bar.prepend(wrap);
	}
	function mountModePicker(composer, settings) {
		if (!composer || composer.querySelector('.huf-deskai-mode')) return;
		chat.ceiling = MODE_ORDER.includes(settings?.max_approval_mode) ? settings.max_approval_mode : 'ask';
		// chat.syncedMode is what the server holds; chat.mode is what the user asked for.
		chat.syncedMode = chat.syncedMode || 'ask';
		chat.mode = chat.mode || chat.syncedMode;
		const wrap = element('div', 'huf-deskai-mode');
		if (chat.ceiling === 'ask') {
			// Only one mode is allowed: plain text, no control.
			const fixed = element('span', 'huf-deskai-mode-chip is-static', '');
			fixed.innerHTML = `${SHIELD}<span class="huf-deskai-mode-label"></span>`;
			fixed.lastChild.textContent = MODE_TEXT.ask.short;
			fixed.title = `${MODE_TERM}: ${MODE_TEXT.ask.label}. ${MODE_TEXT.ask.help}`;
			fixed.setAttribute('aria-label', `${MODE_TERM}: ${MODE_TEXT.ask.label}`);
			wrap.append(fixed);
			modePlace(composer, wrap);
			return;
		}
		const chip = element('button', 'huf-deskai-mode-chip', '');
		chip.type = 'button';
		chip.setAttribute('aria-haspopup', 'menu');
		chip.setAttribute('aria-expanded', 'false');
		const note = element('p', 'huf-deskai-help huf-deskai-mode-note', '');
		note.hidden = true;
		const menu = element('div', 'huf-deskai-mode-menu');
		menu.setAttribute('role', 'menu');
		menu.setAttribute('aria-label', MODE_TERM);
		menu.hidden = true;
		const items = {};
		function close(focus = false) {
			menu.hidden = true;
			chip.setAttribute('aria-expanded', 'false');
			document.removeEventListener('click', outside, true);
			if (focus) chip.focus();
		}
		function outside(event) { if (!wrap.contains(event.target)) close(); }
		for (const mode of MODE_ORDER) {
			const item = element('button', 'huf-deskai-mode-item', '');
			item.type = 'button';
			item.setAttribute('role', 'menuitemradio');
			item.dataset.mode = mode;
			item.append(element('strong', '', MODE_TEXT[mode].label), element('span', 'huf-deskai-help', ''));
			item.addEventListener('click', () => { close(true); void choose(mode); });
			items[mode] = item;
			menu.append(item);
		}
		function render(message = '', invalid = false) {
			chip.innerHTML = `${SHIELD}<span class="huf-deskai-mode-label"></span>${CHEVRON}`;
			chip.querySelector('.huf-deskai-mode-label').textContent = MODE_TEXT[chat.mode].short;
			chip.title = `${MODE_TERM}: ${MODE_TEXT[chat.mode].label}. ${MODE_TEXT[chat.mode].help}`;
			chip.setAttribute('aria-label', `${MODE_TERM}: ${MODE_TEXT[chat.mode].label}. Change`);
			chip.classList.toggle('is-active', chat.mode !== 'ask');
			for (const mode of MODE_ORDER) {
				const locked = modeLocked(mode);
				items[mode].disabled = locked;
				items[mode].setAttribute('aria-checked', String(mode === chat.mode));
				items[mode].lastChild.textContent = locked ? `${MODE_TEXT[mode].help} ${MODE_LOCKED}` : MODE_TEXT[mode].help;
			}
			if (invalid) chip.setAttribute('aria-invalid', 'true'); else chip.removeAttribute('aria-invalid');
			note.textContent = message || (chat.mode !== chat.syncedMode ? 'Applies from your next message.' : '');
			note.hidden = !note.textContent;
			note.classList.toggle('is-error', invalid);
			if (invalid) note.setAttribute('role', 'alert'); else note.removeAttribute('role');
		}
		async function choose(mode) {
			if (modeLocked(mode)) return;
			chat.mode = mode;
			chat.modeSynced = mode === chat.syncedMode;
			render();
			if (chat.conversationId) await syncMode();
		}
		chip.addEventListener('click', () => {
			if (!menu.hidden) return close();
			menu.hidden = false;
			chip.setAttribute('aria-expanded', 'true');
			document.addEventListener('click', outside, true);
			items[chat.mode]?.focus();
		});
		menu.addEventListener('keydown', (event) => {
			if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); }
		});
		chat.closeModeMenu = () => { if (menu.hidden) return false; close(true); return true; };
		chat.modeView = { render };
		wrap.append(chip, menu);
		modePlace(composer, wrap);
		composer.parentElement?.append(note);
		render();
		if (chat.conversationId) void refreshMode();
	}
	// Adopt the server's answer: the effective (possibly lowered) mode and the ceiling.
	function adoptMode(held, asked) {
		if (!MODE_ORDER.includes(held?.mode)) return false;
		if (MODE_ORDER.includes(held.ceiling)) chat.ceiling = held.ceiling;
		chat.mode = chat.syncedMode = held.mode;
		chat.modeSynced = true;
		chat.modeView?.render(asked && asked !== held.mode ? `Your admin limits this to ${MODE_TEXT[held.mode].label}.` : '');
		return true;
	}
	async function refreshMode() {
		if (!chat.conversationId) return;
		try { adoptMode(await call(MODE_READ, { conversation_id: chat.conversationId })); } catch { /* keep what is shown */ }
	}
	async function syncMode() {
		if (!chat.conversationId || chat.modeSynced) return true;
		const asked = chat.mode || 'ask';
		try {
			if (adoptMode(await call(MODE_STAMP, { conversation_id: chat.conversationId, mode: asked }), asked)) return true;
			throw new Error('Unexpected mode response');
		} catch {
			// Never show a mode the server does not hold: go back to the last synced one and say so.
			chat.mode = chat.syncedMode || 'ask';
			chat.modeSynced = true;
			chat.modeView?.render(`Couldn't change ${MODE_TERM_LOWER}. Still on ${MODE_TEXT[chat.mode].label}.`, true);
			return false;
		}
	}

	// "Plan first" switch in the composer toolbar: off by default, turned on by the toggle or when the
	// request asks for a plan, and the person can always switch it off.
	function mountPlanToggle(bar) {
		if (!window.hufDeskaiSteer) return;
		const toggle = element('button', 'huf-deskai-planfirst');
		const check = element('span', 'huf-deskai-planfirst-check', '\u2713');
		check.setAttribute('aria-hidden', 'true');
		toggle.append(check, element('span', 'huf-deskai-planfirst-label', 'Plan first'));
		toggle.type = 'button';
		toggle.title = 'Ask for a plan and approve it before anything is built';
		const banner = element('div', 'huf-deskai-planmode', 'Plan mode: nothing is built until you approve');
		banner.setAttribute('role', 'status');
		banner.hidden = true;
		bar.parentNode?.prepend(banner);
		const sync = () => {
			toggle.setAttribute('aria-pressed', String(!!chat.planFirst));
			toggle.classList.toggle('is-on', !!chat.planFirst);
			banner.hidden = !planPending();
			chat.view?.sync?.();
		};
		toggle.addEventListener('click', async () => {
			const next = !chat.planFirst;
			chat.planFirst = next;
			sync();
			if (!chat.conversationId) return; // applied with the first message
			try { await window.hufDeskaiSteer.setPlanFirst(chat.conversationId, next); } catch { chat.planFirst = !next; sync(); }
		});
		chat.planView = { sync };
		sync();
		const send = bar.querySelector('.huf-deskai-send');
		if (send) send.before(toggle); else bar.append(toggle);
		subscribeSteer();
	}

	function subscribeSteer() {
		chat.unsubSteer?.();
		chat.unsubSteer = window.hufDeskaiSteer ? window.hufDeskaiSteer.subscribe(() => paintAllGuidance()) : null;
	}

	function chatAttach(body, bootstrap) {
		// An app may route this page to its own assistant (deskai_agent_resolvers): a chat with another
		// assistant is not continued with this one.
		const switched = chat.settings?.default_agent && chat.settings.default_agent !== bootstrap.settings.default_agent;
		chat.settings = bootstrap.settings;
		if (switched && chat.conversationId) {
			resetChat();
			saveConversationId(null);
		}
		if (!chat.log) {
			chat.log = element('div', 'huf-deskai-chat-log');
			chat.log.setAttribute('role', 'log');
			chat.log.setAttribute('aria-live', 'polite');
		}
		body.prepend(chat.log);
		// ST2-3: an assistant that cannot answer yet says why before the first message (bootstrap setup_issue)
		const issue = bootstrap.settings?.setup_issue;
		if (issue && issue.message && !chat.log.querySelector('.huf-deskai-setup-issue')) {
			const entry = setupHelpEntry(issue);
			entry.classList.add('huf-deskai-setup-issue');
			chat.log.append(entry);
		}
		const form = element('form', 'huf-deskai-composer');
		const card = element('div', 'huf-deskai-composer-card');
		const input = element('textarea', '', '');
		input.setAttribute('aria-label', `Message the ${agentDisplay(bootstrap.settings).name}`);
		input.placeholder = askPlaceholder();
		input.rows = 1;
		const bar = element('div', 'huf-deskai-composer-bar');
		const send = element('button', 'huf-deskai-send is-empty', '');
		send.type = 'submit';
		send.title = 'Send (Enter)';
		send.setAttribute('aria-label', 'Send');
		send.innerHTML = '<svg class="huf-deskai-send-icon" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg><span class="huf-deskai-send-spin" aria-hidden="true"></span>';
		bar.append(send);
		card.append(input, bar);
		form.append(card);
		// Grow with the text: one line to about eight, then scroll.
		const grow = () => {
			input.style.height = 'auto';
			const lh = parseFloat(getComputedStyle(input).lineHeight) || 21;
			input.style.height = `${Math.min(input.scrollHeight, Math.round(lh * 8))}px`;
			send.classList.toggle('is-empty', !input.value.trim());
		};
		input.addEventListener('input', grow);
		const picker = window.hufDeskaiPicker;
		if (picker) {
			const chips = element('div', 'huf-deskai-chips');
			const pick = element('button', 'huf-deskai-pick', '');
			pick.type = 'button';
			pick.title = 'Point at a field or element on the page';
			pick.setAttribute('aria-label', 'Pick an element on the page');
			pick.innerHTML = '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="6.5"/><path d="M12 2.5v4M12 17.5v4M2.5 12h4M17.5 12h4"/></svg>';
			pick.addEventListener('click', () => { picker.toggle(); });
			card.insertBefore(chips, input);
			bar.prepend(pick);
			const renderPicks = () => {
				const count = picker.getRefs().length;
				pick.setAttribute('aria-pressed', String(picker.isActive()));
				pick.classList.toggle('is-active', picker.isActive());
				chips.hidden = !count;
				picker.renderChips(chips);
				window.hufDeskaiLauncher?.badge?.(chat.launcher, count);
			};
			chat.unsubPicker?.();
			chat.unsubPicker = picker.onChange(renderPicks);
			renderPicks();
		}
		mountModePicker(bar, bootstrap.settings);
		mountPlanToggle(bar);
		const guideHint = element('p', 'huf-deskai-guide-hint', 'Send guidance: it is applied at the agent\u2019s next step.');
		guideHint.hidden = true;
		card.insertBefore(guideHint, input);
		chat.empty = emptyState(bootstrap.context, input);
		chat.empty.hidden = !!chat.log.children.length;
		body.prepend(chat.empty);
		void restoreConversation();
		const submit = () => {
			const text = input.value;
			if (!text.trim()) return;
			if (chat.busy) {
				// A running turn takes guidance, not a new message.
				if (!sendGuidance(text)) return;
				input.value = '';
				grow();
				return;
			}
			input.value = '';
			grow();
			chatSend(text);
		};
		form.addEventListener('submit', (event) => { event.preventDefault(); submit(); });
		input.addEventListener('keydown', (event) => {
			if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submit(); }
		});
		chat.view = { sync: () => {
			const guiding = !!(chat.busy && chat.runId && window.hufDeskaiSteer);
			send.disabled = chat.busy && !guiding;
			send.classList.toggle('is-busy', !!chat.busy && !guiding);
			send.classList.toggle('is-guiding', guiding);
			send.title = guiding ? 'Send guidance (Enter)' : chat.busy ? 'Starting\u2026' : 'Send (Enter)';
			send.setAttribute('aria-label', guiding ? 'Send guidance' : 'Send');
			input.placeholder = guiding ? GUIDE_PLACEHOLDER : (planPending() ? PLAN_PLACEHOLDER : askPlaceholder());
			guideHint.hidden = !guiding;
			form.classList.toggle('is-guiding', guiding);
			window.hufDeskaiLauncher?.setBusy?.(chat.launcher, chat.busy);
			window.hufDeskaiDialogs?.setRunActive?.(chat.busy);
		} };
		chat.view.sync();
		return form;
	}


	// ---- Chat history: New chat, History and the conversation id kept per user -------------

	const HISTORY_LIST = 'huf.ai.deskai.history.api.list_history';
	const HISTORY_GET = 'huf.ai.deskai.history.api.get_history';
	const historyUser = () => window.frappe?.session?.user || null;
	const saveConversationId = (id) => window.hufDeskaiHistory?.saveId(historyUser(), id);

	function resetChat() {
		chat.token += 1; // an answer still in flight belongs to the chat being left
		chat.turnContext = null;
		chat.busy = false;
		chat.seen = new Set();
		chat.history = [];
		chat.cardThisTurn = false;
		chat.firstCard = null;
		chat.runId = null;
		chat.planCard = null;
		chat.planFirst = false;
		chat.guidanceNodes.clear();
		chat.rt?.off();
		chat.rt = null;
		chat.conversationId = null;
		chat.syncedMode = 'ask';
		chat.modeSynced = chat.mode === 'ask';
		chat.log?.querySelectorAll('.huf-deskai-working').forEach(stopWorking);
		chat.activity?.stop?.(); // a timeline whose node was already replaced still owns timers and a socket
		chat.activity = null;
		window.hufDeskaiSteer?.reset?.(); // chips, plan state and listeners belong to the chat being left
		subscribeSteer();
		chat.log?.replaceChildren();
		if (chat.empty) chat.empty.hidden = false;
		chat.view?.sync();
		chat.planView?.sync();
	}

	function newChat() {
		resetChat();
		saveConversationId(null);
		document.querySelectorAll(`#${ROOT_ID} [data-deskai-context]`).forEach((area) => { area.hidden = false; });
		document.querySelector(`#${ROOT_ID} .huf-deskai-composer textarea`)?.focus();
	}

	// A past answer shows what was said and what the assistant did. Cards from earlier sessions are
	// read-only: their one-time approval belongs to the session that proposed them.
	function historyToolNode(item) {
		const result = item.result;
		if (!result || result.status === 'error') return null;
		if (result.status === 'auto_applied') {
			const notice = autoAppliedNotice(result);
			notice.querySelector('.huf-deskai-undo')?.remove();
			return notice;
		}
		if (result.status === 'proposed') {
			// A still-valid approval keeps the actionable card; otherwise the line says to ask again.
			if (item.proposal_live) {
				const card = inlineCard(result, '');
				if (card) return card;
			}
			const heading = KIND_HEADING[result.kind] || 'Change';
			return element('div', 'huf-deskai-chip huf-deskai-history-note', `Proposed earlier: ${heading}. Ask again to apply it.`);
		}
		if (result.status === 'navigate' && result.artifact?.kind === 'navigate') {
			return element('div', 'huf-deskai-chip huf-deskai-history-note', `Opened ${safeRecordText(result.summary || 'a Desk page')}`);
		}
		if (item.tool === 'deskai_get_context' || item.tool === 'deskai_list_web_templates') return readChip(item.tool, result);
		return null;
	}

	// A stored guidance note is an applied chip, never one of the person's own prompts. A chip already on
	// screen for the same run and text (live, from this session) is not drawn a second time.
	// Keyed by (run, text, index): each live chip hides at most one stored note, so the same note
	// sent twice still shows two chips after a reload.
	function liveGuidanceShows(run, text, claimed = new Set()) {
		const chip = (window.hufDeskaiSteer?.getChips() || []).find((c) => {
			const node = chat.guidanceNodes.get(c.id);
			return !claimed.has(c.id) && !!node?.isConnected && c.text === text && (!run || c.runId === run);
		});
		if (chip) claimed.add(chip.id);
		return !!chip;
	}

	function historyGuidanceNode(text, run) {
		const node = guidanceNode({ text, state: 'applied' });
		node.classList.add('is-history');
		if (run) node.dataset.run = run;
		paintGuidance({ state: 'applied' }, node);
		return node;
	}

	// The assistant line that sent the person to "the card" must not point at a card that is not there.
	const CARD_PROMPT = /[^.!?\n]*\b(?:review|check|look at)\b[^.!?\n]*\b(?:card|proposal)\b[^.!?\n]*\b(?:apply|approve|confirm)\b[^.!?\n]*[.!?]?|[^.!?\n]*\b(?:press|click|tap|use)\b[^.!?\n]*\bApply\b[^.!?\n]*[.!?]?/gi;
	function withoutCardPrompt(text) {
		const kept = String(text ?? '').replace(CARD_PROMPT, '').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
		return `${kept}${kept ? '\n\n' : ''}That proposal is no longer active. Ask again to get a fresh one to apply.`;
	}
	// True when this assistant message follows a proposal (in the same stretch, before the next person
	// message) whose approval can no longer be applied.
	function deadProposalAhead(items, index) {
		for (let i = index - 1; i >= 0; i -= 1) {
			const item = items[i];
			if (item.type === 'message' && item.role === 'user') return false;
			if (item.type === 'tool' && item.result?.status === 'proposed') return !item.proposal_live;
		}
		return false;
	}

	function renderHistoryItems(items) {
		const claimed = new Set();
		const list = items || [];
		for (const [index, item] of list.entries()) {
			if (item.type === 'message') {
				const mine = item.role === 'user';
				if (mine) {
					const row = element('p', 'huf-deskai-voice-turn you', String(item.content));
					row.prepend(element('strong', '', 'You: '));
					chat.log.append(row);
				} else chat.log.append(assistantMessage(deadProposalAhead(list, index) ? withoutCardPrompt(item.content) : item.content));
			} else if (item.type === 'guidance') {
				for (const note of item.notes || []) {
					if (!liveGuidanceShows(item.run, note, claimed)) chat.log.append(historyGuidanceNode(note, item.run));
				}
			} else if (item.type === 'tool') {
				const node = historyToolNode(item);
				if (node) chat.log.append(node);
				if (item.result?.status === 'proposed' && item.proposal_live && node?.classList?.contains('huf-deskai-inline-card')) {
					node.dataset.restored = 'true';
				}
			}
		}
		if (chat.empty) chat.empty.hidden = !!chat.log.children.length;
		chat.log.lastElementChild?.scrollIntoView?.({ block: 'end' });
	}

	async function loadConversation(id, { quiet = false } = {}) {
		if (!id || !chat.log) return false;
		const token = chat.token;
		try {
			const loaded = await call(HISTORY_GET, { conversation_id: id });
			// The person started a chat, opened another one or sent a message while this loaded.
			if (chat.token !== token || (quiet && (chat.conversationId || chat.busy))) return false;
			resetChat();
			chat.conversationId = id;
			saveConversationId(id);
			renderHistoryItems(loaded.items);
			chatRealtime(id);
			void showStoredPlan();
			void refreshMode();
			return true;
		} catch (failure) {
			if (quiet) saveConversationId(null); // a stale or foreign id is forgotten, not shown as an error
			else if (chat.log) addEntry(element('p', 'huf-deskai-publish-error', failure.serverMessage || 'That chat could not be opened.'));
			return false;
		}
	}

	// After a reload the last conversation of this user comes back; a remount keeps what is on screen.
	async function restoreConversation() {
		if (chat.restored || chat.conversationId) return;
		chat.restored = true;
		const id = window.hufDeskaiHistory?.loadId(historyUser());
		if (id) await loadConversation(id, { quiet: true });
	}

	function mountHistory(header) {
		window.hufDeskaiHistory?.mount(header, {
			fetchList: async () => (await call(HISTORY_LIST, { limit: 30 }))?.items || [],
			onPick: (id) => { if (id !== chat.conversationId) void loadConversation(id); },
			onNew: newChat,
			activeId: () => chat.conversationId,
		});
	}

	function actionButton(text) {
		const button = element('button', '', text);
		button.type = 'button';
		return button;
	}

	function focusVisible(control) {
		if (control.isConnected && !control.closest('[hidden]')) control.focus();
	}

	// After a failed confirm, bring the card's top (target line and "Not applied" note) back into
	// view; focusing the Review again button alone can scroll them off a phone-height panel.
	function revealCard(section) {
		if (section.isConnected) section.scrollIntoView?.({ block: 'start' });
	}

	function init() {
		if (window.frappe?.boot?.huf_deskai_available === false) return;
		window.frappe?.router?.on('change', start);
		window.jQuery?.(document).on('form-refresh.hufDeskai', start);
		start();
	}

	if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
	else init();
})();
