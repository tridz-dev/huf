/* Huf DeskAI steering client: mid-run guidance chips and plan-first helpers.
 * Plain script, no imports, no DOM. Exposes window.hufDeskaiSteer.
 * Guidance is queued server-side and applied at the next tool-loop round; a chip stays "queued"
 * until the `guidance_applied` realtime event for its run arrives (applied in send order). */
(function () {
	'use strict';
	var API = 'huf.ai.deskai.steer.';
	var PLAN_API = 'huf.ai.deskai.modes.plan_gate.';
	var chips = [];
	var plan = { status: 'off', plan: '', plan_first: false, approved: false, revision: 0 };
	var seq = 0;
	var listeners = [];

	function notify() {
		var snap = { chips: getChips(), plan: getPlan() };
		listeners.slice().forEach(function (fn) { try { fn(snap); } catch (e) { /* listener errors never break state */ } });
	}

	function call(method, args) {
		var csrf = window.frappe && window.frappe.csrf_token;
		return fetch('/api/method/' + method, {
			method: 'POST',
			credentials: 'same-origin',
			headers: { 'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': csrf || '', Accept: 'application/json' },
			body: JSON.stringify(args || {}),
		}).then(function (res) {
			return res.json().then(function (body) {
				if (!res.ok) throw new Error(errorText(body) || 'Request failed');
				return body.message;
			});
		});
	}

	function errorText(body) {
		try {
			var msgs = JSON.parse(body._server_messages || '[]');
			if (msgs.length) return String(JSON.parse(msgs[0]).message || '').replace(/<[^>]+>/g, '');
		} catch (e) { /* fall through */ }
		return (body && (body.exception || body.message)) ? String(body.exception || body.message) : '';
	}

	function getChips() { return chips.map(function (c) { return Object.assign({}, c); }); }
	function getPlan() { return Object.assign({}, plan); }
	function pending(runId) {
		return chips.filter(function (c) { return c.state === 'queued' && (!runId || c.runId === runId); });
	}

	function sendGuidance(runId, text) {
		var clean = String(text == null ? '' : text).trim();
		if (!runId || !clean) return Promise.reject(new Error('A running turn and some text are required'));
		var chip = { id: 'g' + (++seq), runId: runId, text: clean, state: 'queued' };
		chips.push(chip);
		notify();
		return call(API + 'send_guidance', { run_id: runId, text: clean }).then(function (res) {
			chip.sent = true;
			return res;
		}, function (err) {
			chip.state = 'failed';
			chip.error = err && err.message || 'Could not send';
			notify();
			throw err;
		});
	}

	/* Feed every realtime message for the conversation here. Returns true when it was consumed. */
	function handleEvent(msg) {
		if (!msg || typeof msg !== 'object') return false;
		if (msg.type === 'guidance_applied') {
			var left = Math.max(1, Number(msg.count) || 1);
			chips.forEach(function (c) {
				if (left > 0 && c.state === 'queued' && (!msg.agent_run_id || c.runId === msg.agent_run_id)) {
					c.state = 'applied';
					left -= 1;
				}
			});
			notify();
			return true;
		}
		if (msg.type === 'plan_proposed') {
			plan = pickPlan(msg);
			notify();
			return true;
		}
		return false;
	}

	/* Without realtime, ask the server how much guidance is still queued and mark the difference applied. */
	function pollApplied(runId) {
		var queued = pending(runId).filter(function (c) { return c.sent; }).length;
		if (!queued) return Promise.resolve(0);
		return call(API + 'guidance_status', { run_id: runId }).then(function (res) {
			var gone = queued - Math.max(0, Number(res && res.pending) || 0);
			if (gone > 0) handleEvent({ type: 'guidance_applied', agent_run_id: runId, count: gone });
			return Math.max(0, gone);
		}, function () { return 0; });
	}

	/* A finished or cancelled run can no longer apply anything still queued. */
	function runEnded(runId) {
		var changed = false;
		chips.forEach(function (c) {
			if (c.state === 'queued' && c.runId === runId) { c.state = 'failed'; c.error = 'Run ended before it was applied'; changed = true; }
		});
		if (changed) notify();
	}

	function pickPlan(state) {
		return {
			status: state.status || 'off',
			plan: state.plan || '',
			plan_first: !!state.plan_first,
			approved: !!state.approved,
			revision: Number(state.revision) || 0,
		};
	}

	function planCall(method, args) {
		return call(PLAN_API + method, args).then(function (state) { plan = pickPlan(state); notify(); return getPlan(); });
	}

	function approvePlan(conversation) { return planCall('approve_plan', { conversation: conversation }); }
	function editPlan(conversation, text) { return planCall('edit_plan', { conversation: conversation, plan: text }); }
	function rejectPlan(conversation) { return planCall('reject_plan', { conversation: conversation }); }
	function setPlanFirst(conversation, enabled) { return planCall('set_plan_first', { conversation: conversation, enabled: !!enabled }); }
	function notePrompt(conversation, prompt) { return planCall('note_prompt', { conversation: conversation, prompt: prompt }); }
	function loadPlan(conversation) { return planCall('get_plan_state', { conversation: conversation }); }

	function subscribe(fn) {
		listeners.push(fn);
		return function () { listeners = listeners.filter(function (l) { return l !== fn; }); };
	}

	function reset() { chips = []; plan = pickPlan({}); listeners = []; seq = 0; }

	window.hufDeskaiSteer = {
		sendGuidance: sendGuidance, handleEvent: handleEvent, pollApplied: pollApplied, runEnded: runEnded,
		getChips: getChips, pending: pending, getPlan: getPlan, subscribe: subscribe,
		approvePlan: approvePlan, editPlan: editPlan, rejectPlan: rejectPlan,
		setPlanFirst: setPlanFirst, notePrompt: notePrompt, loadPlan: loadPlan, reset: reset,
	};
})();
