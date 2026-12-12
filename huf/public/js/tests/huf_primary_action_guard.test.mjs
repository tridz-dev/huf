import test from "node:test";
import assert from "node:assert/strict";
// package.json is "type": "module", so the plain script loads as ESM; it exposes
// the factory on globalThis (and module.exports under CommonJS).
await import("../huf_primary_action_guard.js");
const createGuard = globalThis.huf_createPrimaryActionGuard;

function makeEnv({ isFormButton = () => true } = {}) {
	const listeners = {};
	let t = 0;
	const buttons = [];
	const doc = {
		addEventListener(type, fn, cap) { (listeners[type] ||= []).push({ fn, cap }); },
		querySelectorAll() { return buttons.filter((b) => b.isConnected); },
	};
	const mkBtn = () => {
		const span = { isConnected: true };
		const btn = {
			isConnected: true, clicks: 0, span,
			closest() { return this; },
			contains(n) { return n === span && span.isConnected; },
			getClientRects() { return [1]; },
			click() { this.clicks++; },
		};
		span.closest = () => btn;
		buttons.push(btn);
		return btn;
	};
	const frames = [];
	const guard = createGuard({ document: doc, now: () => t, raf: (f) => frames.push(f), isFormButton });
	guard.install();
	const fire = (type, target) => (listeners[type] || []).forEach((l) => l.fn({ target }));
	return { listeners, buttons, mkBtn, frames, fire, tick: (ms) => (t += ms), flush: () => frames.splice(0).forEach((f) => f()) };
}

test("normal click -> no synthetic click", () => {
	const e = makeEnv(); const b = e.mkBtn();
	e.fire("pointerdown", b.span); e.fire("pointerup", b.span); e.fire("click", b.span); e.flush();
	assert.equal(b.clicks, 0);
});

test("detached node -> exactly one synthetic click on new button", () => {
	const e = makeEnv(); const old = e.mkBtn();
	e.fire("pointerdown", old.span); e.tick(100);
	old.span.isConnected = false; old.isConnected = false;
	const fresh = e.mkBtn();
	e.fire("pointerup", fresh.span); e.flush(); e.flush();
	assert.equal(fresh.clicks, 1);
	e.fire("pointerup", fresh.span); e.flush();
	assert.equal(fresh.clicks, 1);
});

test("stale >1s -> nothing", () => {
	const e = makeEnv(); const old = e.mkBtn();
	e.fire("pointerdown", old.span); e.tick(1500);
	old.span.isConnected = false;
	const fresh = e.mkBtn();
	e.fire("pointerup", fresh.span); e.flush();
	assert.equal(fresh.clicks, 0);
});

test("double install -> single listener per event", () => {
	const listeners = {};
	const doc = { addEventListener: (t, f) => (listeners[t] ||= []).push(f), querySelectorAll: () => [] };
	const g = createGuard({ document: doc });
	g.install(); g.install();
	assert.equal(listeners.pointerdown.length, 1);
	assert.equal(listeners.pointerup.length, 1);
	assert.equal(listeners.mouseup.length, 1);
	assert.equal(listeners.click.length, 1);
});

test("touch order: node intact at pointerup, detached by mouseup -> one synthetic click", () => {
	const e = makeEnv(); const old = e.mkBtn();
	e.fire("pointerdown", old.span); e.tick(20);
	e.fire("pointerup", old.span); e.flush();
	assert.equal(old.clicks, 0);
	// compat mousedown blurs the field; Frappe re-renders the button
	old.span.isConnected = false; old.isConnected = false;
	const fresh = e.mkBtn(); e.tick(30);
	e.fire("mouseup", fresh.span); e.flush(); e.flush();
	assert.equal(fresh.clicks, 1);
	e.fire("mouseup", fresh.span); e.flush();
	assert.equal(fresh.clicks, 1);
});

test("touch order: intact through mouseup then real click -> no synthetic click", () => {
	const e = makeEnv(); const b = e.mkBtn();
	e.fire("pointerdown", b.span); e.fire("pointerup", b.span);
	e.fire("mouseup", b.span); e.fire("click", b.span); e.flush();
	assert.equal(b.clicks, 0);
});

test("mouseup long after pointerdown with detached node -> nothing", () => {
	const e = makeEnv(); const old = e.mkBtn();
	e.fire("pointerdown", old.span); e.fire("pointerup", old.span); e.tick(1500);
	old.span.isConnected = false; old.isConnected = false;
	const fresh = e.mkBtn();
	e.fire("mouseup", fresh.span); e.flush();
	assert.equal(fresh.clicks, 0);
});

test("mouseup without a prior button pointerdown -> nothing", () => {
	const e = makeEnv(); const b = e.mkBtn();
	e.fire("mouseup", b.span); e.flush();
	assert.equal(b.clicks, 0);
});

test("detached check scheduled, then real click on kept button -> exactly one click", () => {
	const e = makeEnv(); const b = e.mkBtn();
	e.fire("pointerdown", b.span); e.tick(20);
	b.span.isConnected = false; // inner HTML rewritten, same <button> stays connected
	e.fire("pointerup", b.span);
	assert.equal(e.frames.length, 1);
	b.clicks++; e.fire("click", b); // native click lands before the frame
	e.flush();
	assert.equal(b.clicks, 1);
});

test("detached inner node, kept button -> synthetic click targets the kept button", () => {
	const e = makeEnv(); const b = e.mkBtn(); const other = e.mkBtn();
	e.fire("pointerdown", b.span); e.tick(20);
	b.span.isConnected = false;
	e.fire("pointerup", b.span); e.flush();
	assert.equal(b.clicks, 1);
	assert.equal(other.clicks, 0);
});

test("button outside a form page is ignored", () => {
	const e = makeEnv({ isFormButton: () => false }); const old = e.mkBtn();
	e.fire("pointerdown", old.span); e.tick(20);
	old.span.isConnected = false; old.isConnected = false;
	const fresh = e.mkBtn();
	e.fire("pointerup", fresh.span); e.flush();
	assert.equal(fresh.clicks, 0);
});

test("default scope asks cur_frm for its page wrapper", () => {
	const inside = { isConnected: true };
	globalThis.cur_frm = { page: { wrapper: [{ contains: (n) => n === inside }] } };
	try {
		const listeners = {};
		const doc = { addEventListener(t, fn) { (listeners[t] ||= []).push(fn); }, querySelectorAll: () => [] };
		const g = createGuard({ document: doc, now: () => 0, raf: () => {} });
		assert.equal(typeof g.install, "function");
		// No throw and no click when nothing matches; scope function resolves from cur_frm.
		g.install();
		(listeners.pointerdown || []).forEach((fn) => fn({ target: { closest: () => inside } }));
	} finally {
		delete globalThis.cur_frm;
	}
});
