import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import test from "node:test"

const source = await readFile(new URL("./lending_controls.js", import.meta.url), "utf8")
const componentSource = source
	.replace(/^import \{ computed, ref \} from "vue"\s*/m, "")
	.replace("export default {", "const component = {")

function makeComponent(fetch, window = {}) {
	const factory = new Function(
		"computed",
		"ref",
		"fetch",
		"window",
		`${componentSource}\nreturn component;`,
	)
	return factory((get) => ({ get value() { return get() } }), (value) => ({ value }), fetch, window)
}

function response(message) {
	return { ok: true, json: async () => ({ message }) }
}

test("picker queries use the Frappe JSON-string list contract", async () => {
	const requests = []
	const component = makeComponent(async (url, options) => {
		requests.push({ url, args: JSON.parse(options.body) })
		return response([])
	})
	await component.setup({ actions: ["issue_book"] })
	requests.splice(0, requests.length, ...requests.filter(({ url }) => !url.endsWith("display_settings")))

	assert.deepEqual(requests.map(({ args }) => [args.doctype, args.fields, args.filters]), [
		["Book", '["name","title"]', '{"active":1}'],
		["Borrower", '["name","full_name"]', '{"active":1}'],
		["Loan", '["name","book","borrower","due_date"]', '{"status":"On Loan"}'],
	])
	assert.ok(requests.every(({ url }) => url === "/api/method/frappe.client.get_list"))
})

test("authenticated requests use the Studio page's bootstrapped CSRF token", async () => {
	const requests = []
	const component = makeComponent(async (_url, options) => {
		requests.push(options)
		return response([])
	}, { csrf_token: "boot-token" })
	await component.setup({ actions: ["issue_book"] })

	assert.ok(requests.every(({ headers }) => headers["X-Frappe-CSRF-Token"] === "boot-token"))
	assert.ok(requests.every(({ credentials }) => credentials === "same-origin"))
})

test("Issue and Return keep their endpoint payloads as ordinary JSON values", async () => {
	const requests = []
	const component = makeComponent(async (url, options) => {
		requests.push({ url, args: JSON.parse(options.body) })
		return response([])
	})
	const setup = await component.setup({ actions: ["issue_book", "return_book"] })
	await setup.issueBook("BOOK-1", "BORROWER-1", "2026-12-08", "2026-12-15")
	await setup.returnBook("LOAN-1", "2026-12-09")

	assert.deepEqual(requests[4], {
		url: "/api/method/huf.ai.deskai.studio_authoring.lending.issue_book",
		args: { book: "BOOK-1", borrower: "BORROWER-1", issued_on: "2026-12-08", due_date: "2026-12-15" },
	})
	assert.deepEqual(requests[8], {
		url: "/api/method/huf.ai.deskai.studio_authoring.lending.return_book",
		args: { loan: "LOAN-1", returned_on: "2026-12-09" },
	})
})

test("Frappe validation messages are shown as plain text without tracebacks", async () => {
	const message = JSON.stringify([JSON.stringify({ message: "<b>This book already has an active loan</b>" })])
	const component = makeComponent(async (url) =>
		url.endsWith("get_list")
			? response([])
			: { ok: false, status: 417, json: async () => ({ exc_type: "ValidationError", _server_messages: message }) },
	)
	const setup = await component.setup({ actions: ["issue_book"] })
	await setup.issueBook("BOOK-1", "BORROWER-1", "2026-12-08", "2026-12-15")

	assert.equal(setup.statusMessage.value, "This book already has an active loan")
})

test("traceback-only failures use the generic request status", async () => {
	const component = makeComponent(async (url) =>
		url.endsWith("get_list")
			? response([])
			: { ok: false, status: 417, json: async () => ({ message: "Traceback (most recent call last)\nFile 'secret.py'" }) },
	)
	const setup = await component.setup({ actions: ["issue_book"] })
	await setup.issueBook("BOOK-1", "BORROWER-1", "2026-12-08", "2026-12-15")

	assert.equal(setup.statusMessage.value, "Request failed (417)")
})

test("unexpected server failures never expose database or stack details", async () => {
	for (const [status, message] of [
		[500, "Unknown column tabLoan.internal_key"],
		[417, 'File "/private/site/app.py", line 42'],
	]) {
		const serverMessages = JSON.stringify([JSON.stringify({ message })])
		const component = makeComponent(async (url) =>
			url.endsWith("get_list")
				? response([])
				: {
					ok: false,
					status,
					json: async () => ({ exc_type: "ValidationError", _server_messages: serverMessages }),
				},
		)
		const setup = await component.setup({ actions: ["issue_book"] })
		await setup.issueBook("BOOK-1", "BORROWER-1", "2026-12-08", "2026-12-15")

		assert.equal(setup.statusMessage.value, `Request failed (${status})`)
	}
})

test("row mode skips the pickers and returns only the bound loan", async () => {
	const requests = []
	let reloads = 0
	const component = makeComponent(
		async (url, options) => {
			requests.push({ url, args: JSON.parse(options.body) })
			return response({ loan: "LOAN-1", status: "Returned" })
		},
		{ location: { reload: () => { reloads += 1 } } },
	)
	const state = await component.setup({ actions: ["return_book"], loan: "LOAN-1", trigger: "", variant: "solid" })
	assert.equal(requests.length, 0)
	assert.equal(state.rowLoan, "LOAN-1")
	await state.returnBook(state.rowLoan, null)
	assert.deepEqual(requests.map(({ url, args }) => [url.split("/").pop(), args]), [
		["huf.ai.deskai.studio_authoring.lending.return_book", { loan: "LOAN-1" }],
	])
	await new Promise((resolve) => setTimeout(resolve, 800))
	assert.equal(reloads, 1)
})

test("row mode rejects the issue action", async () => {
	const component = makeComponent(async () => response([]))
	await assert.rejects(component.setup({ actions: ["issue_book"], loan: "LOAN-1" }), /Row mode/)
})

test("dates display in the site format and default the due date to 14 days out", async () => {
	const component = makeComponent(async (url) => response(url.endsWith("display_settings") ? { date_format: "dd-mm-yyyy" } : []))
	const setup = await component.setup({ actions: ["issue_book"] })

	assert.match(setup.issuedOn.value, /^\d{2}-\d{2}-\d{4}$/)
	const [d, m, y] = setup.dueDate.value.split("-").map(Number)
	const [d0, m0, y0] = setup.issuedOn.value.split("-").map(Number)
	const days = (new Date(y, m - 1, d) - new Date(y0, m0 - 1, d0)) / 86400000
	assert.equal(Math.round(days), 14)
	assert.equal(setup.dateHint, "dd-mm-yyyy")
})

test("boot date format wins and entered dates are sent as ISO", async () => {
	const requests = []
	const component = makeComponent(
		async (url, options) => {
			requests.push({ url, args: JSON.parse(options.body) })
			return response([])
		},
		{ frappe: { boot: { sysdefaults: { date_format: "mm/dd/yyyy" } } } },
	)
	const setup = await component.setup({ actions: ["issue_book"] })
	await setup.issueBook("B", "R", "12/08/2026", "12/22/2026")
	assert.ok(!requests.some((r) => r.url.endsWith("display_settings")))
	assert.deepEqual(requests.find((r) => r.url.endsWith("issue_book")).args, { book: "B", borrower: "R", issued_on: "2026-12-08", due_date: "2026-12-22" })
	await setup.issueBook("B", "R", "13/40/2026", "12/22/2026")
	assert.equal(setup.statusMessage.value, "Enter dates as mm/dd/yyyy.")
})
