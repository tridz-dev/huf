"""Lifecycle rules for the explicitly registered lending schema."""

from datetime import date

import frappe
from frappe.utils import getdate, nowdate

REGISTRATION_KEY = "huf_lending_schema_registration"
REGISTRATION_VALUE = "lending_v1"
# Sites registered before the rename may still store the older value.
_LEGACY_KINDS = {"lending_v1", "benchmark_lending_v1"}
FIELDS = {
	"Book": {
		"title": ("Data", None, 1),
		"author": ("Data", None, 0),
		"accession_number": ("Data", None, 1),
		"active": ("Check", None, 0),
	},
	"Borrower": {
		"full_name": ("Data", None, 1),
		"contact": ("Data", None, 0),
		"active": ("Check", None, 0),
	},
	"Loan": {
		"book": ("Link", "Book", 1),
		"borrower": ("Link", "Borrower", 1),
		"issued_on": ("Date", None, 1),
		"due_date": ("Date", None, 1),
		"returned_on": ("Date", None, 0),
		"status": ("Select", "On Loan\nReturned", 1),
	},
}
LOAN_FIELDS = ("book", "borrower", "issued_on", "due_date", "returned_on", "status")
ACTIVE_BOOK_COLUMN = "huf_active_book_key"
ACTIVE_BOOK_INDEX = "uniq_huf_loan_active_book"


def validate_loan(doc, method=None):
	"""Validate Loan writes only when the lending schema is registered."""
	if doc.doctype != "Loan" or not is_fixture_registered():
		return

	if doc.is_new():
		_lock_and_validate_new(doc)
		return

	previous = _previous_loan(doc.name, for_update=True)
	if not previous:
		return
	_validate_existing(doc, previous)


def guard_loan_deletion(doc, method=None):
	"""Keep registered loan history unless the disposable fixture is cleaning up."""
	if (
		doc.doctype == "Loan"
		and is_fixture_registered()
		and not getattr(getattr(doc, "flags", None), "in_lending_fixture_cleanup", False)
	):
		_throw("Registered loan history cannot be deleted")


def lock_book(book_name):
	"""Serialize transitions and new issues for a book on its database row."""
	book = frappe.get_doc("Book", book_name, for_update=True)
	return book


def is_fixture_registered():
	"""Return whether this site registered the fixture, failing closed on schema drift."""
	if frappe.db.get_default(REGISTRATION_KEY) not in _LEGACY_KINDS:
		return False

	validate_registered_schema()
	return True


def require_fixture_registered():
	"""Reject endpoint use until this site explicitly registers the fixture."""
	if not is_fixture_registered():
		_throw("Lending actions are not registered on this site")


def is_active_loan_conflict(error):
	"""Identify only the named lending uniqueness violation."""
	return ACTIVE_BOOK_INDEX in str(error)


def validate_registered_schema():
	"""Raise when a registered site no longer matches the supported schema."""
	for doctype, expected_fields in FIELDS.items():
		if not frappe.db.exists("DocType", doctype):
			_throw(f"Registered lending schema is missing {doctype}")
		definition = frappe.get_doc("DocType", doctype)
		if not definition.custom or definition.module != "Huf":
			_throw(f"Registered lending schema has an incompatible {doctype} definition")
		actual_fields = {
			field.fieldname: (field.fieldtype, field.options or None, int(field.reqd or 0))
			for field in definition.fields
		}
		if actual_fields != expected_fields:
			_throw(f"Registered lending schema has incompatible fields on {doctype}")
	_validate_active_book_constraint()


def provision_active_book_constraint():
	"""Install the active-loan uniqueness constraint for an explicitly provisioned fixture."""
	if frappe.db.get_default(REGISTRATION_KEY) not in _LEGACY_KINDS:
		_throw("Cannot provision lending constraint without the exact fixture registration")
	_validate_registered_fields()
	duplicates = frappe.db.sql(
		"""SELECT book FROM `tabLoan` WHERE status = 'On Loan'
		GROUP BY book HAVING COUNT(*) > 1 LIMIT 1""",
		as_dict=True,
	)
	if duplicates:
		_throw(f"Cannot register lending fixture: duplicate active loans for {duplicates[0]['book']}")

	columns = _loan_columns()
	if ACTIVE_BOOK_COLUMN not in columns:
		frappe.db.sql(
			f"""ALTER TABLE `tabLoan` ADD COLUMN `{ACTIVE_BOOK_COLUMN}` VARCHAR(140)
			GENERATED ALWAYS AS (CASE WHEN `status` = 'On Loan' THEN `book` ELSE NULL END) PERSISTENT"""
		)
	indexes = _loan_indexes()
	if not indexes:
		frappe.db.sql(
			f"ALTER TABLE `tabLoan` ADD UNIQUE INDEX `{ACTIVE_BOOK_INDEX}` (`{ACTIVE_BOOK_COLUMN}`)"
		)
	_validate_active_book_constraint()


def _validate_registered_fields():
	for doctype, expected_fields in FIELDS.items():
		if not frappe.db.exists("DocType", doctype):
			_throw(f"Registered lending schema is missing {doctype}")
		definition = frappe.get_doc("DocType", doctype)
		if not definition.custom or definition.module != "Huf":
			_throw(f"Registered lending schema has an incompatible {doctype} definition")
		actual_fields = {
			field.fieldname: (field.fieldtype, field.options or None, int(field.reqd or 0))
			for field in definition.fields
		}
		if actual_fields != expected_fields:
			_throw(f"Registered lending schema has incompatible fields on {doctype}")


def _validate_active_book_constraint():
	columns = _loan_columns()
	column = columns.get(ACTIVE_BOOK_COLUMN)
	if (
		not column
		or "GENERATED" not in str(column.get("EXTRA", "")).upper()
		or str(column.get("DATA_TYPE", "")).lower() != "varchar"
		or int(column.get("CHARACTER_MAXIMUM_LENGTH") or 0) != 140
		or _normalize_expression(column.get("GENERATION_EXPRESSION"))
		!= "case when `status` = 'on loan' then `book` else null end"
	):
		_throw("Registered lending schema is missing the active-loan generated key")
	if _loan_indexes() != [(ACTIVE_BOOK_INDEX, ACTIVE_BOOK_COLUMN)]:
		_throw("Registered lending schema is missing the active-loan unique constraint")


def _loan_columns():
	rows = frappe.db.sql(
		"""SELECT COLUMN_NAME, EXTRA, GENERATION_EXPRESSION, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH
		FROM information_schema.COLUMNS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabLoan'""",
		as_dict=True,
	)
	return {row["COLUMN_NAME"]: row for row in rows}


def _loan_indexes():
	rows = frappe.db.sql(
		"""SELECT INDEX_NAME, NON_UNIQUE, COLUMN_NAME FROM information_schema.STATISTICS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'tabLoan' AND INDEX_NAME = %s""",
		(ACTIVE_BOOK_INDEX,),
		as_dict=True,
	)
	return [
		(row["INDEX_NAME"], row["COLUMN_NAME"])
		for row in rows
		if int(row["NON_UNIQUE"]) == 0
	]


def _normalize_expression(expression):
	return " ".join(str(expression or "").lower().replace("(", " ").replace(")", " ").split())


def _lock_and_validate_new(doc):
	book = lock_book(doc.book)
	_validate_dates(doc)
	if doc.status != "On Loan" or doc.returned_on:
		_throw("A new loan must start as On Loan with no Returned On date")
	if not book.active:
		_throw("This book is inactive")
	borrower = frappe.get_doc("Borrower", doc.borrower, for_update=True)
	if not borrower.active:
		_throw("This borrower is inactive")


def _validate_existing(doc, previous):
	if previous["status"] == "Returned":
		if any(doc.get(field) != previous[field] for field in LOAN_FIELDS):
			_throw("Returned loans are historical and cannot be changed")
		return
	if previous["status"] != "On Loan":
		_throw("Only an active loan can be changed")
	for field in ("book", "borrower", "issued_on"):
		if doc.get(field) != previous[field]:
			_throw(f"{field.replace('_', ' ').title()} cannot be changed after issue")
	if doc.status not in ("On Loan", "Returned"):
		_throw("Loan status must be On Loan or Returned")
	_validate_dates(doc)
	if doc.status == "On Loan":
		if doc.returned_on:
			_throw("An active loan cannot have a Returned On date")
		return
	if not doc.returned_on:
		_throw("Returned On is required when returning a loan")
	returned_on = _date(doc.returned_on, "Returned On")
	issued_on = _date(doc.issued_on, "Issued On")
	if returned_on < issued_on:
		_throw("Returned On cannot be before Issued On")
	if returned_on > getdate(nowdate()):
		_throw("Returned On cannot be in the future")


def _validate_dates(doc):
	issued_on = _date(doc.issued_on, "Issued On")
	due_date = _date(doc.due_date, "Due Date")
	if issued_on > getdate(nowdate()):
		_throw("Issued On cannot be in the future")
	if due_date < issued_on:
		_throw("Due Date cannot be before Issued On")


def _previous_loan(name, *, for_update=False):
	return frappe.db.get_value("Loan", name, list(LOAN_FIELDS), as_dict=True, for_update=for_update)


def _date(value, label):
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(value)
	except (TypeError, ValueError):
		_throw(f"{label} must be a valid date")


def _throw(message):
	frappe.throw(message, frappe.ValidationError)
