// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest"
import {
	createStudioLendingAdapter,
	LENDING_ENDPOINTS,
	type LendingRequest,
} from "./studioLendingAdapter"

describe("Studio lending adapter", () => {
	it("loads only permission-checked active selector records through get_list", async () => {
		const request = vi.fn<LendingRequest>(async () => ({ data: [{ name: "ROW-1" }] }))
		const adapter = createStudioLendingAdapter(request)

		expect(await adapter.loadBooks()).toEqual([{ name: "ROW-1" }])
		expect(await adapter.loadBorrowers()).toEqual([{ name: "ROW-1" }])
		expect(await adapter.loadActiveLoans()).toEqual([{ name: "ROW-1" }])
		expect(request.mock.calls.map(([endpoint]) => endpoint)).toEqual([
			"frappe.client.get_list",
			"frappe.client.get_list",
			"frappe.client.get_list",
		])
		expect(request.mock.calls.map(([, payload]) => payload)).toMatchObject([
			{ doctype: "Book", filters: { active: 1 }, fields: ["name", "title", "author", "accession_number"] },
			{ doctype: "Borrower", filters: { active: 1 }, fields: ["name", "full_name"] },
			{ doctype: "Loan", filters: { status: "On Loan" }, fields: ["name", "book", "borrower", "issued_on", "due_date"] },
		])
	})

	it("sends fixed issue and return POSTs, reports states, and refreshes on success", async () => {
		const request = vi.fn<LendingRequest>(async () => ({ status: "ok" }))
		const refresh = vi.fn()
		const states: string[] = []
		const adapter = createStudioLendingAdapter(request, refresh, (action, state) => {
			states.push(`${action}:${state.status}`)
		})

		await adapter.issueBook(" BOOK-1 ", "BORROWER-1", "2026-12-01", "2026-12-15")
		await adapter.returnBook("LOAN-1", "2026-12-07")

		expect(request.mock.calls).toEqual([
			[
				LENDING_ENDPOINTS.issue,
				{ book: "BOOK-1", borrower: "BORROWER-1", issued_on: "2026-12-01", due_date: "2026-12-15" },
			],
			[LENDING_ENDPOINTS.return, { loan: "LOAN-1", returned_on: "2026-12-07" }],
		])
		expect(states).toEqual(["issue:pending", "issue:success", "return:pending", "return:success"])
		expect(refresh).toHaveBeenCalledTimes(2)
	})

	it("keeps errors visible and does not refresh when an action fails", async () => {
		const request = vi.fn(async () => {
			throw new Error("The loan is no longer active.")
		})
		const refresh = vi.fn()
		const adapter = createStudioLendingAdapter(request, refresh)

		await expect(adapter.returnBook("LOAN-1")).rejects.toThrow("The loan is no longer active.")
		expect(adapter.getState("return")).toEqual({
			status: "error",
			message: "The loan is no longer active.",
		})
		expect(refresh).not.toHaveBeenCalled()
	})

	it("rejects malformed action input before making a request", async () => {
		const request = vi.fn()
		const adapter = createStudioLendingAdapter(request)

		await expect(adapter.issueBook("", "BORROWER-1", "2026-12-01", "2026-12-15")).rejects.toThrow(
			"Book is required.",
		)
		await expect(adapter.returnBook("LOAN-1", "2026-02-31")).rejects.toThrow(
			"Returned On must be a valid date.",
		)
		expect(adapter.getState("return")).toEqual({
			status: "error",
			message: "Returned On must be a valid date.",
		})
		expect(request).not.toHaveBeenCalled()
	})
})
