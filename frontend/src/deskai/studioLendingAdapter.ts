/** Fixed browser adapter for the registered benchmark lending actions in Studio. */

export const LENDING_ENDPOINTS = {
	issue: "huf.ai.deskai.studio_authoring.lending.issue_book",
	return: "huf.ai.deskai.studio_authoring.lending.return_book",
} as const

export type ActionState =
	| { status: "idle" | "pending" }
	| { status: "error"; message: string }
	| { status: "success"; message: string }

export type LendingRecord = Record<string, unknown> & { name: string }
export type LendingRequest = (endpoint: string, payload: Record<string, unknown>) => Promise<unknown>
export type LendingRefresh = () => void | Promise<void>
export type LendingStateListener = (action: "issue" | "return", state: ActionState) => void

type FrappeListResponse<T> = { data?: T[]; message?: T[] }

const LIST_ENDPOINT = "frappe.client.get_list"

const SELECTORS = {
	books: {
		doctype: "Book",
		fields: ["name", "title", "author", "accession_number"],
		filters: { active: 1 },
		order_by: "title asc",
	},
	borrowers: {
		doctype: "Borrower",
		fields: ["name", "full_name"],
		filters: { active: 1 },
		order_by: "full_name asc",
	},
	loans: {
		doctype: "Loan",
		fields: ["name", "book", "borrower", "issued_on", "due_date"],
		filters: { status: "On Loan" },
		order_by: "due_date asc",
	},
} as const

/** Use Frappe's authenticated POST API without accepting a proposal-supplied method. */
export async function postFrappe(endpoint: string, payload: Record<string, unknown>): Promise<unknown> {
	const csrfToken = (globalThis as typeof globalThis & { frappe?: { csrf_token?: string } }).frappe
		?.csrf_token
	const response = await fetch(`/api/method/${endpoint}`, {
		method: "POST",
		credentials: "same-origin",
		headers: {
			"Content-Type": "application/json",
			...(csrfToken ? { "X-Frappe-CSRF-Token": csrfToken } : {}),
		},
		body: JSON.stringify(payload),
	})
	const body = (await response.json()) as { message?: unknown; exc?: string }
	if (!response.ok) throw new Error(body.exc || `Request failed (${response.status})`)
	return body.message
}

/**
 * Keep the action and selector surface fixed. Frappe get_list enforces read,
 * field-level and configured row permissions; client filters only narrow results.
 */
export function createStudioLendingAdapter(
	request: LendingRequest = postFrappe,
	refresh: LendingRefresh = () => undefined,
	listen: LendingStateListener = () => undefined,
) {
	const state: Record<"issue" | "return", ActionState> = {
		issue: { status: "idle" },
		return: { status: "idle" },
	}

	async function loadSelector(key: keyof typeof SELECTORS): Promise<LendingRecord[]> {
		const config = SELECTORS[key]
		const result = (await request(LIST_ENDPOINT, {
			doctype: config.doctype,
			fields: [...config.fields],
			filters: config.filters,
			order_by: config.order_by,
			limit_page_length: 100,
		})) as FrappeListResponse<LendingRecord> | LendingRecord[] | null
		if (Array.isArray(result)) return result
		return result?.data ?? result?.message ?? []
	}

	async function runAction(
		action: "issue" | "return",
		endpoint: (typeof LENDING_ENDPOINTS)["issue" | "return"],
		getPayload: () => Record<string, unknown>,
	): Promise<unknown> {
		setState(action, { status: "pending" })
		try {
			const result = await request(endpoint, getPayload())
			await refresh()
			setState(action, { status: "success", message: "Saved successfully." })
			return result
		} catch (error) {
			setState(action, { status: "error", message: errorMessage(error) })
			throw error
		}
	}

	function setState(action: "issue" | "return", next: ActionState) {
		state[action] = next
		listen(action, next)
	}

	return {
		getState: (action: "issue" | "return") => state[action],
		loadBooks: () => loadSelector("books"),
		loadBorrowers: () => loadSelector("borrowers"),
		loadActiveLoans: () => loadSelector("loans"),
		issueBook: (book: string, borrower: string, issuedOn: string, dueDate: string) =>
			runAction("issue", LENDING_ENDPOINTS.issue, () => ({
				book: requireId(book, "Book"),
				borrower: requireId(borrower, "Borrower"),
				issued_on: requireDate(issuedOn, "Issued On"),
				due_date: requireDate(dueDate, "Due Date"),
			})),
		returnBook: (loan: string, returnedOn?: string) =>
			runAction("return", LENDING_ENDPOINTS.return, () => ({
				loan: requireId(loan, "Loan"),
				...(returnedOn ? { returned_on: requireDate(returnedOn, "Returned On") } : {}),
			})),
	}
}

function requireId(value: string, label: string): string {
	if (typeof value !== "string" || !value.trim()) throw new Error(`${label} is required.`)
	return value.trim()
}

function requireDate(value: string, label: string): string {
	const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
	if (!match) throw new Error(`${label} must be a valid date.`)
	const [, year, month, day] = match
	const parsed = new Date(Date.UTC(Number(year), Number(month) - 1, Number(day)))
	if (
		Number.isNaN(parsed.getTime()) ||
		parsed.getUTCFullYear() !== Number(year) ||
		parsed.getUTCMonth() !== Number(month) - 1 ||
		parsed.getUTCDate() !== Number(day)
	) {
		throw new Error(`${label} must be a valid date.`)
	}
	return value
}

function errorMessage(error: unknown): string {
	return error instanceof Error ? error.message : "The action could not be completed."
}
