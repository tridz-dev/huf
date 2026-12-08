"""Preflight rejects invalid schema bundles before persistence starts."""

# ruff: noqa: S101

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from huf.ai.deskai import contracts
from huf.ai.deskai.app_builder import apply, validation


@pytest.fixture
def persistence_boundary(monkeypatch):
	db = SimpleNamespace(
		exists=lambda doctype, name: (doctype, name) in {("Role", "Staff"), ("Module Def", "Huf")},
		get_value=lambda doctype, name, field: int(field == "desk_access"),
	)
	frappe_stub = SimpleNamespace(db=db, has_permission=lambda *args, **kwargs: True)
	get_doc = Mock()
	frappe_stub.get_doc = get_doc
	monkeypatch.setattr(validation, "frappe", frappe_stub)
	monkeypatch.setattr(apply, "frappe", frappe_stub)
	monkeypatch.setattr(apply, "_require_builder", lambda: None)
	return get_doc


def _doctype(name, fieldname="title"):
	return {
		"name": name,
		"fields": [{"label": "Title", "fieldname": fieldname, "fieldtype": "Data"}],
	}


def _blueprint(doctypes):
	return {"title": "Library Desk", "role": "Staff", "doctypes": doctypes, "reports": []}


def test_invalid_later_doctype_is_rejected_before_any_insert(persistence_boundary):
	get_doc = persistence_boundary
	spec = _blueprint([_doctype("First Record"), _doctype("Second Record", "autoname")])

	with pytest.raises(contracts.ContractError, match="reserved or duplicate"):
		apply.apply_blueprint(spec)

	get_doc.assert_not_called()


def test_native_reserved_document_property_is_rejected_before_any_insert(persistence_boundary):
	get_doc = persistence_boundary
	spec = _blueprint([_doctype("First Record"), _doctype("Second Record", "doctype")])

	with pytest.raises(contracts.ContractError, match="reserved or duplicate"):
		apply.apply_blueprint(spec)

	get_doc.assert_not_called()


def test_duplicate_generated_autoname_prefixes_are_rejected(persistence_boundary):
	get_doc = persistence_boundary
	spec = _blueprint([_doctype("Customer Alpha"), _doctype("Customer Beta")])

	with pytest.raises(contracts.ContractError, match="same autoname prefix"):
		apply.apply_blueprint(spec)

	get_doc.assert_not_called()


@pytest.mark.parametrize(
	"filters",
	[
		[["status", "=", "Unknown"]],
		[["status", "in", ["Open", "Unknown"]]],
		[["created_on", "=", "2026-02-30"]],
		[["created_at", "=", "not-a-datetime"]],
	],
)
def test_invalid_select_and_date_report_filters_are_rejected(filters):
	doctype = {
		"fields": [
			{"fieldname": "status", "fieldtype": "Select", "options": "Open\nClosed"},
			{"fieldname": "created_on", "fieldtype": "Date"},
			{"fieldname": "created_at", "fieldtype": "Datetime"},
		]
	}

	with pytest.raises(contracts.ContractError):
		validation._filters(filters, {"status", "created_on", "created_at"}, doctype)


def test_select_filter_error_names_the_planned_options():
	doctype = {
		"fields": [
			{"fieldname": "status", "fieldtype": "Select", "options": "Issued\nReturned"}
		]
	}

	with pytest.raises(contracts.ContractError, match="Issued, Returned"):
		validation._filters([["status", "=", "Overdue"]], {"status"}, doctype)


@pytest.mark.parametrize("operator", ["=", "in"])
def test_valid_select_report_filter_values_are_preserved(operator):
	doctype = {
		"fields": [
			{"fieldname": "status", "fieldtype": "Select", "options": "Issued\nReturned"}
		]
	}
	value = "Returned" if operator == "=" else ["Issued", "Returned"]

	assert validation._filters([["status", operator, value]], {"status"}, doctype) == [
		["status", operator, value]
	]


@pytest.mark.parametrize("timespan", ["this week", "next week", "last 6 months"])
def test_native_frappe_date_timespans_are_accepted(timespan):
	doctype = {"fields": [{"fieldname": "due_date", "fieldtype": "Date"}]}

	assert validation._filters(
		[["due_date", "timespan", timespan]], {"due_date"}, doctype
	) == [["due_date", "timespan", timespan]]


@pytest.mark.parametrize(
	("fieldtype", "timespan"),
	[("Data", "this week"), ("Date", "due this week"), ("Datetime", "next 12 days")],
)
def test_invalid_timespan_field_or_value_is_rejected(fieldtype, timespan):
	doctype = {"fields": [{"fieldname": "due_date", "fieldtype": fieldtype}]}

	with pytest.raises(contracts.ContractError, match="Date or Datetime.*supported Frappe timespan"):
		validation._filters([["due_date", "timespan", timespan]], {"due_date"}, doctype)


def test_iso_date_range_filters_validate_every_value():
	doctype = {"fields": [{"fieldname": "due_date", "fieldtype": "Date"}]}

	with pytest.raises(contracts.ContractError, match="valid ISO values"):
		validation._filters(
			[["due_date", "in", ["2026-12-08", "2026-02-30"]]], {"due_date"}, doctype
		)


def test_blank_optional_select_report_filter_is_preserved():
	doctype = {"fields": [{"fieldname": "status", "fieldtype": "Select", "options": "Open\nClosed"}]}

	assert validation._filters([["status", "=", ""]], {"status"}, doctype) == [["status", "=", ""]]
