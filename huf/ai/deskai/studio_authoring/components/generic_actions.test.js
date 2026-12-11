import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import test from "node:test"

const source = await readFile(new URL("./generic_actions.js", import.meta.url), "utf8")
const componentSource = source
	.replace(/^import \{ ref \} from "vue"\s*/m, "")
	.replace("export default {", "const component = {")

function makeComponent(fetch, window = {}) {
	return new Function("ref", "fetch", "window", `${componentSource}\nreturn component;`)(
		(value) => ({ value }),
		fetch,
		window,
	)
}

const ok = (message) => ({ ok: true, json: async () => ({ message }) })

test("row action posts only the app, action id and record name", async () => {
	const calls = []
	const component = makeComponent(async (url, options) => (calls.push({ url, body: JSON.parse(options.body) }), ok({})), { csrf_token: "t" })
	const state = component.setup({ app: "tasks", action: "close_task", kind: "transition", row: "TODO-1" })
	await state.submit()
	assert.equal(calls[0].url, "/api/method/huf.ai.deskai.studio_authoring.generic_actions.run_action")
	assert.deepEqual(calls[0].body, { app: "tasks", action: "close_task", name: "TODO-1" })
})

test("create_doc sends entered values and blocks missing required fields", async () => {
	const calls = []
	const component = makeComponent(async (_u, options) => (calls.push(JSON.parse(options.body)), ok({})))
	const state = component.setup({ app: "tasks", action: "add_task", kind: "create_doc", fields: [{ fieldname: "description", label: "Description", reqd: 1 }] })
	await state.submit()
	assert.equal(calls.length, 0)
	assert.match(state.statusMessage.value, /required/)
	state.setValue("description", "Buy milk")
	await state.submit()
	assert.deepEqual(calls[0], { app: "tasks", action: "add_task", values: { description: "Buy milk" } })
})

test("permission errors surface the server message; unknown kinds and rowless actions are rejected", async () => {
	const body = { _server_messages: JSON.stringify([JSON.stringify({ message: "No permission for ToDo" })]) }
	const component = makeComponent(async () => ({ ok: false, status: 417, json: async () => body }))
	const state = component.setup({ app: "a", action: "x", kind: "set_field", row: "R1" })
	await state.submit()
	assert.equal(state.statusMessage.value, "No permission for ToDo")
	assert.throws(() => component.setup({ app: "a", action: "x", kind: "call_api" }))
	assert.throws(() => component.setup({ app: "a", action: "x", kind: "transition" }))
})

test("Date fields use the site format and send ISO dates", async () => {
	const calls = []
	const component = makeComponent(async (url, options) => (calls.push({ url, body: JSON.parse(options.body) }), ok(url.endsWith("display_settings") ? { date_format: "dd-mm-yyyy" } : {})))
	const state = component.setup({ app: "t", action: "add", kind: "create_doc", fields: [{ fieldname: "due", label: "Due", fieldtype: "Date" }] })
	await new Promise((resolve) => setTimeout(resolve, 0))
	assert.equal(state.placeholderFor({ fieldtype: "Date" }), "dd-mm-yyyy")
	assert.equal(state.inputType("Date"), "text")
	state.setValue("due", "09-12-2026")
	assert.equal(state.fieldText({ fieldname: "due", fieldtype: "Date" }), "09-12-2026")
	await state.submit()
	assert.deepEqual(calls.at(-1).body.values, { due: "2026-12-09" })
	state.setValue("due", "nope")
	await state.submit()
	assert.match(state.statusMessage.value, /dd-mm-yyyy/)
})
