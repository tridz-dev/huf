"""Issue and return books in the generated lending DocTypes."""

from datetime import date
from uuid import uuid4

import frappe

from huf.ai.api_support import require_permission
from frappe.utils import getdate, nowdate

from huf.ai.deskai.studio_authoring.lending_lifecycle import (
	is_active_loan_conflict,
	require_fixture_registered,
)


@frappe.whitelist(methods=["POST"])
def issue_book(book: str, borrower: str, issued_on: str, due_date: str):
	require_fixture_registered()
	_require_librarian()
	_ensure_permission("Book", "read")
	_ensure_permission("Borrower", "read")
	_ensure_permission("Loan", "write")

	issued_date = _date(issued_on, "Issued On")
	due = _date(due_date, "Due Date")
	if issued_date > getdate(nowdate()):
		frappe.throw("Issued On cannot be in the future", frappe.ValidationError)
	if due < issued_date:
		frappe.throw("Due Date cannot be before Issued On", frappe.ValidationError)

	# Give ordinary conflicts a clear message; the generated unique key still
	# arbitrates concurrent issues for the same book.
	book_doc = frappe.get_doc("Book", book)
	book_doc.check_permission("read")
	borrower_doc = frappe.get_doc("Borrower", borrower)
	borrower_doc.check_permission("read")
	if not book_doc.active:
		frappe.throw("This book is inactive", frappe.ValidationError)
	if not borrower_doc.active:
		frappe.throw("This borrower is inactive", frappe.ValidationError)
	if frappe.db.exists("Loan", {"book": book, "status": "On Loan"}):
		frappe.throw("This book already has an active loan", frappe.ValidationError)

	loan = frappe.get_doc(
		{
			"doctype": "Loan",
			"book": book,
			"borrower": borrower,
			"issued_on": issued_date,
			"due_date": due,
			"status": "On Loan",
		}
	)
	try:
		loan.insert(set_name=f"LOAN-{uuid4().hex}")
	except Exception as error:
		if not is_active_loan_conflict(error):
			raise
		frappe.clear_messages()
		frappe.throw("This book already has an active loan", frappe.ValidationError)
	return {"loan": loan.name, "status": loan.status}


@frappe.whitelist(methods=["POST"])
def return_book(loan: str, returned_on: str | None = None):
	require_fixture_registered()
	_require_librarian()
	_ensure_permission("Loan", "write")

	return_date = _date(returned_on if returned_on is not None else nowdate(), "Returned On")
	loan_doc = frappe.get_doc("Loan", loan, for_update=True)
	loan_doc.check_permission("write")
	if loan_doc.status == "Returned":
		frappe.throw("This loan has already been returned", frappe.ValidationError)
	if loan_doc.status != "On Loan":
		frappe.throw("Only an active loan can be returned", frappe.ValidationError)

	issued_date = _date(loan_doc.issued_on, "Issued On")
	if return_date < issued_date:
		frappe.throw("Returned On cannot be before Issued On", frappe.ValidationError)
	if return_date > getdate(nowdate()):
		frappe.throw("Returned On cannot be in the future", frappe.ValidationError)

	loan_doc.returned_on = return_date
	loan_doc.status = "Returned"
	loan_doc.save()
	return {"loan": loan_doc.name, "status": loan_doc.status, "returned_on": str(return_date)}


def _require_librarian():
	if "Librarian" not in frappe.get_roles():
		frappe.throw("Librarian role is required", frappe.PermissionError)


def _ensure_permission(doctype, permission):
	frappe.has_permission(doctype, permission, throw=True)


def _date(value, label):
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(value)
	except (TypeError, ValueError):
		frappe.throw(f"{label} must be a valid date", frappe.ValidationError)


@frappe.whitelist(methods=["GET", "POST"])
def display_settings():
	"""Site display formats for Studio forms; read-only. Logged-in users only (never guests)."""
	require_permission(frappe.session.user != "Guest", "Log in to read display settings")
	return {"date_format": frappe.db.get_single_value("System Settings", "date_format") or "yyyy-mm-dd"}
