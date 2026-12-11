"""Focused checks for the lending lifecycle endpoints."""

# ruff: noqa: S101

from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, call

import frappe
import pytest

# The benchless Frappe stub models arbitrary attributes as MagicMocks, including
# decorators. Preserve the endpoint functions so the same checks can run offline.
if isinstance(frappe.whitelist, Mock):
	frappe.whitelist = lambda **kwargs: lambda function: function

from huf.ai.deskai.studio_authoring import lending, lending_lifecycle


class ValidationError(Exception):
	pass


class PermissionError(Exception):
	pass


@pytest.fixture
def server(monkeypatch):
	book = SimpleNamespace(name="BOOK-1", active=1, check_permission=Mock())
	borrower = SimpleNamespace(name="BORROWER-1", active=1, check_permission=Mock())
	loan = SimpleNamespace(
		name="LOAN-1",
		book="BOOK-1",
		borrower="BORROWER-1",
		status="On Loan",
		issued_on=date(2026, 12, 1),
		due_date=date(2026, 12, 10),
		returned_on=None,
		insert=Mock(),
		check_permission=Mock(),
		save=Mock(),
	)
	db = SimpleNamespace(
		exists=Mock(return_value=False),
		get_value=Mock(return_value=None),
		get_default=Mock(return_value=lending_lifecycle.REGISTRATION_VALUE),
	)

	def get_doc(*args, **kwargs):
		if isinstance(args[0], dict):
			return loan
		return {
			("Book", "BOOK-1"): book,
			("Borrower", "BORROWER-1"): borrower,
			("Loan", "LOAN-1"): loan,
		}.get(args[:2], loan)

	get_doc = Mock(side_effect=get_doc)
	frappe_mock = SimpleNamespace(
		get_roles=Mock(return_value=["Librarian"]),
		has_permission=Mock(return_value=True),
		db=db,
		get_all=Mock(return_value=[]),
		get_doc=get_doc,
		clear_messages=Mock(),
		throw=lambda message, error: (_ for _ in ()).throw(error(message)),
		PermissionError=PermissionError,
		ValidationError=ValidationError,
	)
	monkeypatch.setattr(lending, "frappe", frappe_mock)
	monkeypatch.setattr(lending_lifecycle, "frappe", frappe_mock)
	monkeypatch.setattr(lending_lifecycle, "is_fixture_registered", lambda: True)
	monkeypatch.setattr(lending, "nowdate", lambda: "2026-12-07")
	monkeypatch.setattr(lending, "getdate", date.fromisoformat)
	return frappe_mock, loan


@pytest.fixture
def lifecycle(monkeypatch):
	book = SimpleNamespace(active=1)
	borrower = SimpleNamespace(active=1)
	previous = {
		"book": "BOOK-1",
		"borrower": "BORROWER-1",
		"issued_on": date(2026, 12, 1),
		"due_date": date(2026, 12, 10),
		"returned_on": None,
		"status": "On Loan",
	}

	def get_value(doctype, name, fields, **kwargs):
		if doctype == "Loan" and isinstance(name, dict):
			return None
		return previous.copy()

	db = SimpleNamespace(
		exists=Mock(return_value=True),
		get_value=Mock(side_effect=get_value),
		get_default=Mock(return_value=lending_lifecycle.REGISTRATION_VALUE),
		sql=Mock(side_effect=lambda query, *args, **kwargs: (
			[{"COLUMN_NAME": lending_lifecycle.ACTIVE_BOOK_COLUMN,
			  "EXTRA": "VIRTUAL GENERATED",
			  "GENERATION_EXPRESSION": "case when `status` = 'On Loan' then `book` else NULL end",
			  "DATA_TYPE": "varchar",
			  "CHARACTER_MAXIMUM_LENGTH": 140}]
			if "information_schema.COLUMNS" in query else
			[{"INDEX_NAME": lending_lifecycle.ACTIVE_BOOK_INDEX, "NON_UNIQUE": 0,
			  "COLUMN_NAME": lending_lifecycle.ACTIVE_BOOK_COLUMN}]
			if "information_schema.STATISTICS" in query else []
		)),
	)

	def schema_fields(doctype):
		return [
			SimpleNamespace(fieldname=name, fieldtype=fieldtype, options=options, reqd=reqd)
			for name, (fieldtype, options, reqd) in lending_lifecycle.FIELDS[doctype].items()
		]

	definitions = {
		"Book": SimpleNamespace(
			custom=1,
			module="Huf",
			fields=schema_fields("Book"),
		),
		"Borrower": SimpleNamespace(
			custom=1,
			module="Huf",
			fields=schema_fields("Borrower"),
		),
		"Loan": SimpleNamespace(
			custom=1,
			module="Huf",
			fields=schema_fields("Loan"),
		),
	}
	frappe_mock = SimpleNamespace(
		db=db,
		get_doc=Mock(
			side_effect=lambda doctype, name, **kwargs: {
				("Book", "BOOK-1"): book,
				("Borrower", "BORROWER-1"): borrower,
				("DocType", "Book"): definitions["Book"],
				("DocType", "Borrower"): definitions["Borrower"],
				("DocType", "Loan"): definitions["Loan"],
			}.get((doctype, name))
		),
		throw=lambda message, error: (_ for _ in ()).throw(error(message)),
		ValidationError=ValidationError,
	)
	monkeypatch.setattr(lending_lifecycle, "frappe", frappe_mock)
	monkeypatch.setattr(lending_lifecycle, "nowdate", lambda: "2026-12-07")
	monkeypatch.setattr(lending_lifecycle, "getdate", date.fromisoformat)
	return frappe_mock, previous, book


def test_native_validation_is_scoped_to_registered_fixture(lifecycle):
	frappe_mock, _, _ = lifecycle
	doc = SimpleNamespace(doctype="Loan")
	frappe_mock.db.get_default.return_value = None

	lending_lifecycle.validate_loan(doc)

	frappe_mock.get_doc.assert_not_called()


def test_registered_incompatible_schema_fails_closed(lifecycle):
	frappe_mock, _, _ = lifecycle
	original_get_doc = frappe_mock.get_doc.side_effect

	def get_doc(doctype, name, **kwargs):
		if (doctype, name) == ("DocType", "Loan"):
			return SimpleNamespace(custom=1, module="Huf", fields=[])
		return original_get_doc(doctype, name, **kwargs)

	frappe_mock.get_doc.side_effect = get_doc
	with pytest.raises(ValidationError, match="incompatible fields on Loan"):
		lending_lifecycle.is_fixture_registered()


def test_native_issue_locks_book_without_scanning_active_loans(lifecycle):
	frappe_mock, _, book = lifecycle
	doc = SimpleNamespace(
		doctype="Loan",
		book="BOOK-1",
		borrower="BORROWER-1",
		issued_on=date(2026, 12, 1),
		due_date=date(2026, 12, 10),
		returned_on=None,
		status="On Loan",
		is_new=lambda: True,
	)

	lending_lifecycle.validate_loan(doc)

	frappe_mock.get_doc.assert_any_call("Book", "BOOK-1", for_update=True)
	frappe_mock.db.get_value.assert_not_called()
	assert book.active
	assert frappe_mock.get_doc.call_args_list.index(
		call("Book", "BOOK-1", for_update=True)
	) < frappe_mock.get_doc.call_args_list.index(call("Borrower", "BORROWER-1", for_update=True))


def test_registered_schema_requires_active_loan_unique_constraint(lifecycle):
	frappe_mock, _, _ = lifecycle
	frappe_mock.db.sql.side_effect = lambda query, *args, **kwargs: (
		[] if "information_schema.STATISTICS" in query else
		[{"COLUMN_NAME": lending_lifecycle.ACTIVE_BOOK_COLUMN,
		  "EXTRA": "VIRTUAL GENERATED",
		  "GENERATION_EXPRESSION": "case when `status` = 'On Loan' then `book` else NULL end",
		  "DATA_TYPE": "varchar", "CHARACTER_MAXIMUM_LENGTH": 140}]
	)
	with pytest.raises(ValidationError, match="missing the active-loan unique constraint"):
		lending_lifecycle.is_fixture_registered()


def test_constraint_provisioning_requires_exact_registration(lifecycle):
	frappe_mock, _, _ = lifecycle
	frappe_mock.db.get_default.return_value = "other_fixture"
	with pytest.raises(ValidationError, match="exact fixture registration"):
		lending_lifecycle.provision_active_book_constraint()
	frappe_mock.db.sql.assert_not_called()


def test_constraint_provisioning_rejects_existing_duplicate_active_loans(lifecycle):
	frappe_mock, _, _ = lifecycle
	original_sql = frappe_mock.db.sql.side_effect
	frappe_mock.db.sql.side_effect = lambda query, *args, **kwargs: (
		[{"book": "BOOK-1"}] if "GROUP BY book" in query else original_sql(query, *args, **kwargs)
	)
	with pytest.raises(ValidationError, match="duplicate active loans for BOOK-1"):
		lending_lifecycle.provision_active_book_constraint()

	assert not any("ALTER TABLE" in call.args[0] for call in frappe_mock.db.sql.call_args_list)


def test_existing_loan_validation_locks_only_loan(lifecycle):
	frappe_mock, _, _ = lifecycle
	doc = SimpleNamespace(
		doctype="Loan",
		name="LOAN-1",
		book="BOOK-1",
		borrower="BORROWER-1",
		issued_on=date(2026, 12, 1),
		due_date=date(2026, 12, 10),
		returned_on=None,
		status="On Loan",
		is_new=lambda: False,
		get=lambda field: getattr(doc, field),
	)

	lending_lifecycle.validate_loan(doc)

	assert not any(
		(call.args[0] == "Book" and call.args[1] == "BOOK-1")
		or (call.args[0] == "Borrower" and call.args[1] == "BORROWER-1")
		for call in frappe_mock.get_doc.call_args_list
	)
	assert frappe_mock.db.get_value.call_args.kwargs["for_update"] is True


def test_registered_loan_deletion_is_guarded(lifecycle):
	_, _, _ = lifecycle
	doc = SimpleNamespace(doctype="Loan", flags=SimpleNamespace())

	with pytest.raises(ValidationError, match="cannot be deleted"):
		lending_lifecycle.guard_loan_deletion(doc)


def test_native_return_requires_a_valid_return_date(lifecycle):
	_, previous, _ = lifecycle
	doc = SimpleNamespace(
		doctype="Loan",
		name="LOAN-1",
		book="BOOK-1",
		borrower="BORROWER-1",
		issued_on=date(2026, 12, 1),
		due_date=date(2026, 12, 10),
		returned_on=date(2026, 11, 30),
		status="Returned",
		is_new=lambda: False,
		get=lambda field: getattr(doc, field),
	)

	with pytest.raises(ValidationError, match="before Issued On"):
		lending_lifecycle.validate_loan(doc)

	assert previous["status"] == "On Loan"


def test_native_return_accepts_a_valid_transition(lifecycle):
	_, _, _ = lifecycle
	doc = SimpleNamespace(
		doctype="Loan",
		name="LOAN-1",
		book="BOOK-1",
		borrower="BORROWER-1",
		issued_on=date(2026, 12, 1),
		due_date=date(2026, 12, 10),
		returned_on=date(2026, 12, 5),
		status="Returned",
		is_new=lambda: False,
		get=lambda field: getattr(doc, field),
	)

	lending_lifecycle.validate_loan(doc)


def test_native_returned_loan_is_immutable(lifecycle):
	_, previous, _ = lifecycle
	previous["status"] = "Returned"
	previous["returned_on"] = date(2026, 12, 5)
	doc = SimpleNamespace(
		doctype="Loan",
		name="LOAN-1",
		book="BOOK-1",
		borrower="BORROWER-1",
		issued_on=date(2026, 12, 1),
		due_date=date(2026, 12, 11),
		returned_on=date(2026, 12, 5),
		status="Returned",
		is_new=lambda: False,
		get=lambda field: getattr(doc, field),
	)

	with pytest.raises(ValidationError, match="historical and cannot be changed"):
		lending_lifecycle.validate_loan(doc)


def test_issue_checks_permissions_and_leaves_serialized_validation_to_lifecycle(server):
	frappe_mock, loan = server

	result = lending.issue_book("BOOK-1", "BORROWER-1", "2026-12-01", "2026-12-10")

	frappe_mock.get_doc.assert_any_call("Book", "BOOK-1")
	frappe_mock.get_doc.assert_any_call("Borrower", "BORROWER-1")
	frappe_mock.db.get_value.assert_not_called()
	frappe_mock.has_permission.assert_has_calls(
		[
			call("Book", "read", throw=True),
			call("Borrower", "read", throw=True),
			call("Loan", "write", throw=True),
		]
	)
	assert result == {"loan": "LOAN-1", "status": "On Loan"}
	loan.insert.assert_called_once()
	assert loan.insert.call_args.kwargs["set_name"].startswith("LOAN-")


def test_issue_maps_only_active_book_constraint_conflict(server):
	frappe_mock, loan = server
	loan.insert.side_effect = Exception("Duplicate entry for key 'uniq_huf_loan_active_book'")
	with pytest.raises(ValidationError, match="already has an active loan"):
		lending.issue_book("BOOK-1", "BORROWER-1", "2026-12-01", "2026-12-10")
	frappe_mock.clear_messages.assert_called_once()

	loan.insert.side_effect = Exception("Duplicate entry for key 'PRIMARY'")
	with pytest.raises(Exception, match="PRIMARY"):
		lending.issue_book("BOOK-1", "BORROWER-1", "2026-12-01", "2026-12-10")


def test_issue_reports_active_loan_before_unique_key_validation(server):
	frappe_mock, loan = server
	frappe_mock.db.exists.return_value = True

	with pytest.raises(ValidationError, match="This book already has an active loan"):
		lending.issue_book("BOOK-1", "BORROWER-1", "2026-12-01", "2026-12-10")

	loan.insert.assert_not_called()


def test_issue_rejects_due_date_before_issue_date(server):
	with pytest.raises(ValidationError, match="before Issued On"):
		lending.issue_book("BOOK-1", "BORROWER-1", "2026-12-01", "2026-11-30")


def test_return_rejects_a_repeat_return(server):
	frappe_mock, loan = server
	loan.status = "Returned"
	loan.returned_on = date(2026, 12, 5)

	with pytest.raises(ValidationError, match="already been returned"):
		lending.return_book("LOAN-1", "2026-12-07")

	frappe_mock.get_doc.assert_any_call("Loan", "LOAN-1", for_update=True)
	assert not any(call.args[0] == "Book" for call in frappe_mock.get_doc.call_args_list)
	loan.save.assert_not_called()


def test_return_validates_explicit_date_before_loading_loan(server):
	frappe_mock, _ = server
	with pytest.raises(ValidationError, match="Returned On must be a valid date"):
		lending.return_book("LOAN-1", "not-a-date")
	frappe_mock.get_doc.assert_not_called()


def test_return_rejects_a_return_date_before_issue(server):
	_, loan = server
	with pytest.raises(ValidationError, match="before Issued On"):
		lending.return_book("LOAN-1", "2026-11-30")
	loan.save.assert_not_called()


def test_non_librarian_is_rejected_before_database_access(server):
	frappe_mock, _ = server
	frappe_mock.get_roles.return_value = ["Desk User"]

	with pytest.raises(PermissionError, match="Librarian role is required"):
		lending.issue_book("BOOK-1", "BORROWER-1", "2026-12-01", "2026-12-10")
	frappe_mock.db.get_value.assert_not_called()


def test_unregistered_endpoint_is_rejected_before_role_or_database_checks(server, monkeypatch):
	frappe_mock, _ = server
	monkeypatch.setattr(lending_lifecycle, "is_fixture_registered", lambda: False)

	with pytest.raises(ValidationError, match="not registered on this site"):
		lending.issue_book("BOOK-1", "BORROWER-1", "2026-12-01", "2026-12-10")
	frappe_mock.get_roles.assert_not_called()
	frappe_mock.db.get_value.assert_not_called()


def test_legacy_registration_value_is_still_accepted(lifecycle):
	frappe_mock, _, _ = lifecycle
	frappe_mock.db.get_default.return_value = "benchmark_lending_v1"
	assert lending_lifecycle.is_fixture_registered() is True
	frappe_mock.db.get_default.return_value = "unknown_value"
	assert lending_lifecycle.is_fixture_registered() is False
