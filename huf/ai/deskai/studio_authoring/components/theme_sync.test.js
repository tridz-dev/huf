import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import test from "node:test"

const source = (await readFile(new URL("./theme_sync.js", import.meta.url), "utf8")).replace("export function setup", "function setup").replace("export default setup", "")

function run({ pref, dark = false }) {
	const attrs = {}
	const listeners = []
	const media = {
		matches: dark,
		addEventListener: (_, fn) => listeners.push(fn),
		removeEventListener: (_, fn) => listeners.splice(listeners.indexOf(fn), 1),
	}
	const document = { documentElement: { setAttribute: (k, v) => (attrs[k] = v) } }
	const window = { frappe: pref ? { boot: { desk_theme: pref } } : undefined, matchMedia: () => media }
	new Function("document", "window", `${source}\nreturn setup();`)(document, window)
	return { attrs, media, listeners }
}

test("explicit desk theme wins over the OS scheme", () => {
	assert.equal(run({ pref: "Dark", dark: false }).attrs["data-theme"], "dark")
	const light = run({ pref: "Light", dark: true })
	assert.equal(light.attrs["data-theme"], "light")
	assert.equal(light.listeners.length, 0)
})

test("Automatic or missing boot follows prefers-color-scheme and its changes", () => {
	for (const pref of ["Automatic", undefined]) {
		const r = run({ pref, dark: true })
		assert.equal(r.attrs["data-theme"], "dark")
		r.media.matches = false
		r.listeners[0]()
		assert.equal(r.attrs["data-theme"], "light")
	}
})

test("Studio loads the page script's default export", async () => {
	const mod = await import("./theme_sync.js")
	assert.equal(typeof mod.default, "function")
})
