/* HUF_OWNED_COMPONENT_SOURCE:huf_lending_controls:v1 */

import { computed, ref } from "vue"

const ISSUE = "huf.ai.deskai.studio_authoring.lending.issue_book"
const RETURN = "huf.ai.deskai.studio_authoring.lending.return_book"
const LIST = "frappe.client.get_list"

const lendingValidationMessages = new Set([
	"Issued On cannot be in the future",
	"Due Date cannot be before Issued On",
	"This book is inactive",
	"This borrower is inactive",
	"This book already has an active loan",
	"This loan has already been returned",
	"Only an active loan can be returned",
	"Returned On cannot be before Issued On",
	"Returned On cannot be in the future",
	"Issued On must be a valid date",
	"Due Date must be a valid date",
	"Returned On must be a valid date",
])

class LendingRequestError extends Error {}

const DATE_FORMATS = new Set([
	"yyyy-mm-dd", "dd-mm-yyyy", "dd/mm/yyyy", "dd.mm.yyyy", "mm-dd-yyyy", "mm/dd/yyyy", "mm.dd.yyyy", "dd-mmm-yyyy",
])
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
const DATE_SETTINGS = "huf.ai.deskai.studio_authoring.lending.display_settings"

function isoDate(date) {
	const pad = (n) => String(n).padStart(2, "0")
	return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function addDays(date, days) {
	const next = new Date(date.getTime())
	next.setDate(next.getDate() + days)
	return next
}

// ISO yyyy-mm-dd -> the site's date format (frappe.boot.sysdefaults.date_format).
function formatDate(iso, format) {
	const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "")
	if (!match) return ""
	const [, y, m, d] = match
	const sep = format.includes("/") ? "/" : format.includes(".") ? "." : "-"
	if (format === "dd-mmm-yyyy") return `${d}-${MONTHS[+m - 1]}-${y}`
	return format.split(sep).map((part) => (part === "yyyy" ? y : part === "mm" ? m : d)).join(sep)
}

// Site-format text -> ISO yyyy-mm-dd, or "" when it is not a valid date.
function parseDate(text, format) {
	const value = String(text || "").trim()
	if (/^\d{4}-\d{2}-\d{2}$/.test(value) && format !== "yyyy-mm-dd") return validIso(value)
	const sep = format.includes("/") ? "/" : format.includes(".") ? "." : "-"
	const parts = value.split(sep)
	const order = format.split(sep)
	if (parts.length !== 3) return ""
	let y, m, d
	order.forEach((key, i) => {
		if (key === "yyyy") y = parts[i]
		else if (key === "mmm") m = String(MONTHS.findIndex((n) => n.toLowerCase() === parts[i].toLowerCase()) + 1)
		else if (key === "mm") m = parts[i]
		else d = parts[i]
	})
	if (!/^\d{4}$/.test(y || "") || !/^\d{1,2}$/.test(m || "") || !/^\d{1,2}$/.test(d || "")) return ""
	return validIso(`${y}-${m.padStart(2, "0")}-${d.padStart(2, "0")}`)
}

function validIso(iso) {
	const date = new Date(`${iso}T00:00:00`)
	return Number.isNaN(date.getTime()) || isoDate(date) !== iso ? "" : iso
}

async function siteDateFormat() {
	const boot = typeof window !== "undefined" ? window.frappe?.boot?.sysdefaults?.date_format : ""
	if (DATE_FORMATS.has(boot)) return boot
	try {
		const settings = await request(DATE_SETTINGS, {})
		if (DATE_FORMATS.has(settings?.date_format)) return settings.date_format
	} catch {
		// The site format is a display nicety; fall back to an unambiguous one.
	}
	return "yyyy-mm-dd"
}

function listRequest(args) {
	return request(LIST, {
		...args,
		fields: JSON.stringify(args.fields),
		filters: JSON.stringify(args.filters),
	})
}

async function request(method, args) {
	const csrfToken = window.csrf_token || window.frappe?.csrf_token
	const response = await fetch(`/api/method/${method}`, {
		method: "POST",
		credentials: "same-origin",
		headers: {
			"Content-Type": "application/json",
			...(csrfToken ? { "X-Frappe-CSRF-Token": csrfToken } : {}),
		},
		body: JSON.stringify(args),
	})
	const body = await response.json()
	if (!response.ok) throw new LendingRequestError(responseErrorMessage(body, response.status))
	return body.message
}

function responseErrorMessage(body, status) {
	if (status === 417 && body?.exc_type === "ValidationError") {
		const message = plainText(firstServerMessage(body._server_messages))
		if (lendingValidationMessages.has(message)) return message
	}
	return `Request failed (${status})`
}

function firstServerMessage(value) {
	if (typeof value !== "string") return ""
	try {
		const parsed = JSON.parse(value)
		const first = Array.isArray(parsed) ? parsed[0] : parsed
		const entry = typeof first === "string" ? JSON.parse(first) : first
		if (typeof entry === "string") return entry
		if (entry && typeof entry === "object") return entry.message || entry.title || ""
	} catch {
		return ""
	}
	return ""
}

function plainText(value) {
	if (typeof value !== "string") return ""
	if (typeof DOMParser !== "undefined") {
		const parsed = new DOMParser().parseFromString(value, "text/html")
		parsed.querySelectorAll("script, style").forEach((node) => node.remove())
		return (parsed.body.textContent || "").replace(/\s+/g, " ").trim()
	}
	return value.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim()
}

export default {
	props: {
		actions: { type: Array, required: true },
		// Compact modes used by the page compiler: a button that opens the form in a panel,
		// or a per-row Return button bound to one loan name.
		trigger: { type: String, required: false, default: "" },
		variant: { type: String, required: false, default: "solid" },
		loan: { type: String, required: false, default: "" },
	},
	async setup(props) {
		const allowedActions = new Set(["issue_book", "return_book"])
		if (
			!Array.isArray(props.actions) ||
			props.actions.length === 0 ||
			props.actions.some((action) => !allowedActions.has(action))
		) {
			throw new Error("Unsupported Huf lending action")
		}
		const rowLoan = typeof props.loan === "string" ? props.loan : ""
		if (rowLoan && (props.actions.length !== 1 || props.actions[0] !== "return_book")) {
			throw new Error("Row mode supports only return_book")
		}
		const compact = Boolean(rowLoan || props.trigger)
		const open = ref(false)
		const books = ref([])
		const borrowers = ref([])
		const loans = ref([])
		const selectedBook = ref("")
		const selectedBorrower = ref("")
		const selectedLoan = ref("")
		const dateFormat = rowLoan ? "yyyy-mm-dd" : await siteDateFormat()
		const dateHint = dateFormat
		const issuedOn = ref(formatDate(today(), dateFormat))
		const dueDate = ref(formatDate(isoDate(addDays(new Date(), 14)), dateFormat))
		const returnedOn = ref(formatDate(today(), dateFormat))
		const statusMessage = ref("")
		const bookOptions = computed(() => books.value.map((book) => ({ label: book.title, value: book.name })))
		const borrowerOptions = computed(() =>
			borrowers.value.map((borrower) => ({ label: borrower.full_name, value: borrower.name })),
		)
		const loanOptions = computed(() =>
			loans.value.map((loan) => ({
				label: `${loan.book} — ${loan.borrower} (due ${loan.due_date})`,
				value: loan.name,
			})),
		)
		const loadChoices = async () => {
			const results = await Promise.allSettled([
				listRequest({
					doctype: "Book",
					fields: ["name", "title"],
					filters: { active: 1 },
					order_by: "title asc",
					limit_page_length: 100,
				}),
				listRequest({
					doctype: "Borrower",
					fields: ["name", "full_name"],
					filters: { active: 1 },
					order_by: "full_name asc",
					limit_page_length: 100,
				}),
				listRequest({
					doctype: "Loan",
					fields: ["name", "book", "borrower", "due_date"],
					filters: { status: "On Loan" },
					order_by: "due_date asc",
					limit_page_length: 100,
				}),
			])
			if (results[0].status === "fulfilled") books.value = results[0].value || []
			if (results[1].status === "fulfilled") borrowers.value = results[1].value || []
			if (results[2].status === "fulfilled") loans.value = results[2].value || []
			const failure = results.find((result) => result.status === "rejected")
			const names = ["books", "borrowers", "open loans"]
			const failed = results.flatMap((result, i) => (result.status === "rejected" ? [names[i]] : []))
			if (failed.length) {
				const detail = failure.reason instanceof LendingRequestError ? ` (${failure.reason.message})` : ""
				statusMessage.value = `Could not load ${failed.join(", ")}${detail}. Check your access and try again.`
			}
		}
		const issueBook = async (book, borrower, issuedText, dueText) => {
			const issued_on = parseDate(issuedText, dateFormat)
			const due_date = parseDate(dueText, dateFormat)
			if (issuedText && dueText && (!issued_on || !due_date)) {
				statusMessage.value = `Enter dates as ${dateFormat}.`
				return
			}
			if (!book || !borrower || !issued_on || !due_date) {
				statusMessage.value = "Choose a book, borrower, issue date, and due date."
				return
			}
			try {
				await request(ISSUE, { book, borrower, issued_on, due_date })
				statusMessage.value = "Book issued."
				if (!rowLoan) await loadChoices()
				refreshPage()
			} catch (error) {
				statusMessage.value = error instanceof LendingRequestError ? error.message : "The book could not be issued."
			}
		}
		const returnBook = async (loan, returnedText) => {
			const returned_on = returnedText ? parseDate(returnedText, dateFormat) : ""
			if (returnedText && !returned_on) {
				statusMessage.value = `Enter the date as ${dateFormat}.`
				return
			}
			if (!loan) {
				statusMessage.value = "Choose an open loan to return."
				return
			}
			try {
				await request(RETURN, { loan, ...(returned_on ? { returned_on } : {}) })
				statusMessage.value = "Book returned."
				if (!rowLoan) await loadChoices()
				refreshPage()
			} catch (error) {
				statusMessage.value = error instanceof LendingRequestError ? error.message : "The book could not be returned."
			}
		}
		// Compact modes sit beside page data sources this component cannot see, so reload the page
		// once the write succeeds to show the new rows and counts.
		function refreshPage() {
			if (compact) setTimeout(() => window.location?.reload?.(), 700)
		}
		function today() {
			return isoDate(new Date())
		}
		if (!rowLoan) await loadChoices()
		return {
			actions: [...new Set(props.actions)],
			open,
			rowLoan,
			bookOptions,
			borrowerOptions,
			loanOptions,
			selectedBook,
			selectedBorrower,
			selectedLoan,
			issuedOn,
			dueDate,
			returnedOn,
			dateHint,
			statusMessage,
			issueBook,
			returnBook,
		}
	},
}
