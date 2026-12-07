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
		new MutationObserver(sweep).observe(document.documentElement, { childList: true, subtree: true });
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
			throw error;
		}
		return data.message;
	}

	function sameContext(first, second) {
		return first && second && ['site', 'user', 'route', 'doctype', 'docname', 'modified']
			.every((key) => first[key] === second[key]);
	}

	function element(tag, className, text) {
		const node = document.createElement(tag);
		if (className) node.className = className;
		if (text) node.textContent = text;
		return node;
	}

	function mount(bootstrap, studio) {
		if (!bootstrap.settings.enabled || document.getElementById(ROOT_ID)) return;
		const { launcher_position: launcherPosition, launcher_style: launcherStyle } = bootstrap.settings;
		const position = {
			'Bottom Left': 'left',
			'Right Middle': 'right middle',
			'Top Right': 'right top',
		}[launcherPosition] ?? 'right';
		const root = element('div', `huf-deskai ${position}`);
		root.id = ROOT_ID;
		const launcher = element('button', 'huf-deskai-launcher', launcherStyle === 'Icon + Label' ? 'Huf assistant' : '');
		launcher.type = 'button';
		launcher.setAttribute('aria-expanded', 'false');
		launcher.setAttribute('aria-controls', 'huf-deskai-panel');
		launcher.setAttribute('aria-label', 'Open Huf assistant');
		launcher.append(element('span', 'huf-deskai-mark', 'H'));

		const panel = element('section', 'huf-deskai-panel');
		panel.id = 'huf-deskai-panel';
		panel.setAttribute('aria-label', 'Huf assistant');
		panel.setAttribute('aria-modal', 'false');
		panel.hidden = true;
		const header = element('header', 'huf-deskai-header');
		const titleBlock = element('div', 'huf-deskai-title-block');
		titleBlock.append(element('span', 'huf-deskai-eyebrow', 'DESK ASSISTANT'), element('h2', '', 'Huf assistant'));
		const close = element('button', 'huf-deskai-close', 'Close');
		close.type = 'button';
		close.setAttribute('aria-label', 'Close Huf assistant');
		header.append(titleBlock, close);

		const context = element('div', 'huf-deskai-context');
		const record = bootstrap.context.doctype && bootstrap.context.docname
			? `${bootstrap.context.doctype} · ${bootstrap.context.docname}`
			: 'Current Desk page';
		context.append(element('span', 'huf-deskai-context-label', 'CONTEXT'), element('span', '', record));
		const body = element('div', 'huf-deskai-body');
		body.append(element('p', 'huf-deskai-intro', 'Your Desk context is ready.'));
		const status = element('div', 'huf-deskai-status', 'Messaging is not available yet. This assistant will open when its action policy is ready.');
		status.setAttribute('role', 'status');
		body.append(status);
		const composer = element('form', 'huf-deskai-composer');
		const input = element('textarea', '', '');
		input.setAttribute('aria-label', 'Message the Huf assistant');
		input.placeholder = 'Messaging is not available yet';
		input.disabled = true;
		const send = element('button', 'huf-deskai-send', 'Send');
		send.type = 'button';
		send.disabled = true;
		composer.append(input, send);
		panel.append(header, context, body);
		if (studio) {
			body.replaceChildren();
			mountStudioReview(body, bootstrap.context, studio);
		} else panel.append(composer);
		root.append(launcher, panel);
		document.body.append(root);

		function setOpen(open, focus = true) {
			panel.hidden = !open;
			launcher.setAttribute('aria-expanded', String(open));
			if (!focus) return;
			if (open) close.focus();
			else launcher.focus();
		}
		launcher.addEventListener('click', () => setOpen(panel.hidden));
		close.addEventListener('click', () => setOpen(false));
		composer.addEventListener('submit', (event) => event.preventDefault());
		panel.addEventListener('keydown', (event) => {
			if (event.key === 'Escape') setOpen(false);
		});
		return setOpen;
	}

	const STUDIO_API = 'huf.ai.deskai.studio_action_api';
	const STUDIO_ACTION = 'studio_draft_text';
	let requestedContext;

	async function start(force = false) {
		const context = currentContext();
		if (force !== true && sameContext(context, requestedContext)) return;
		const previous = document.getElementById(ROOT_ID);
		const stayOpen = previous?.querySelector('[aria-expanded="true"]')
			&& requestedContext?.route === context?.route;
		const restoreFocus = previous?.contains(document.activeElement);
		previous?.remove();
		requestedContext = context;
		if (!context) return;
		try {
			const response = await call(API, { context });
			if (response?.settings?.version !== 1 || response.context?.context_id !== context.context_id) return;
			const studio = response.settings.enabled ? await studioTarget(response) : null;
			if (requestedContext !== context || !sameContext(context, currentContext())) return;
			const setOpen = mount(response, studio);
			if (stayOpen) setOpen?.(true, restoreFocus);
		} catch {
			console.debug('DeskAI bootstrap unavailable; launcher not mounted.');
		}
	}

	async function studioTarget({ context, settings }) {
		if (context.doctype !== 'Studio Page' || !settings.allowed_actions?.includes(STUDIO_ACTION)
			|| !sameContext(context, currentContext())) return null;
		const form = window.cur_frm;
		const doc = form.doc;
		if (doc.is_standard || !doc.studio_app || !form.has_perm('write')) return null;
		const heading = findStudioHeading(doc.draft_blocks || doc.blocks);
		if (!heading) return null;
		try {
			const [access, app] = await Promise.all([
				call('frappe.client.get_doc_permissions', { doctype: 'Studio App', docname: doc.studio_app }),
				call('frappe.client.get_value', {
					doctype: 'Studio App', filters: { name: doc.studio_app }, fieldname: ['route', 'is_standard'],
				}),
			]);
			if (!access?.permissions?.read || !access.permissions.write || app?.is_standard !== 0) return null;
			return { ...heading, appName: doc.studio_app, link: studioLink(doc, app) };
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
		const target = element('p', 'huf-deskai-draft-target', `${studio.appName} · Revision ${context.modified}`);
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

	function actionButton(text) {
		const button = element('button', '', text);
		button.type = 'button';
		return button;
	}

	function focusVisible(control) {
		if (control.isConnected && !control.closest('[hidden]')) control.focus();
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
