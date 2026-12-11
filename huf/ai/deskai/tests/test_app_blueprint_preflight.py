"""Preflight rejects invalid schema bundles before persistence starts."""

# ruff: noqa: S101

import json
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
		get_default=lambda key: None,
		set_default=lambda *args: None,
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


def test_colliding_generated_prefixes_are_made_unique_not_rejected(persistence_boundary):
	# a live build failed at apply on "Library Book"/"Library Borrower" (both LIBRARYB)
	from huf.ai.deskai.app_builder.validation import validate_blueprint

	spec = _blueprint([_doctype("Customer Alpha"), _doctype("Customer Beta")])
	blueprint = validate_blueprint(spec["args"]["blueprint"] if "args" in spec else spec)
	assert apply._prefixes(blueprint) == {"Customer Alpha": "CUSTOMER", "Customer Beta": "CUSTOME2"}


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
	doctype = {"fields": [{"fieldname": "status", "fieldtype": "Select", "options": "Issued\nReturned"}]}

	with pytest.raises(contracts.ContractError, match="Issued, Returned"):
		validation._filters([["status", "=", "Overdue"]], {"status"}, doctype)


@pytest.mark.parametrize("operator", ["=", "in"])
def test_valid_select_report_filter_values_are_preserved(operator):
	doctype = {"fields": [{"fieldname": "status", "fieldtype": "Select", "options": "Issued\nReturned"}]}
	value = "Returned" if operator == "=" else ["Issued", "Returned"]

	assert validation._filters([["status", operator, value]], {"status"}, doctype) == [
		["status", operator, value]
	]


@pytest.mark.parametrize("timespan", ["this week", "next week", "last 6 months"])
def test_native_frappe_date_timespans_are_accepted(timespan):
	doctype = {"fields": [{"fieldname": "due_date", "fieldtype": "Date"}]}

	assert validation._filters([["due_date", "timespan", timespan]], {"due_date"}, doctype) == [
		["due_date", "timespan", timespan]
	]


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
		validation._filters([["due_date", "in", ["2026-12-08", "2026-02-30"]]], {"due_date"}, doctype)


def test_blank_optional_select_report_filter_is_preserved():
	doctype = {"fields": [{"fieldname": "status", "fieldtype": "Select", "options": "Open\nClosed"}]}

	assert validation._filters([["status", "=", ""]], {"status"}, doctype) == [["status", "=", ""]]


@pytest.mark.parametrize(
	("fieldtype", "operand"), [("Date", "2026-12-08"), ("Datetime", "2026-12-08 12:00:00")]
)
def test_valid_iso_report_filters_are_preserved(fieldtype, operand):
	doctype = {"fields": [{"fieldname": "due_date", "fieldtype": fieldtype}]}
	filters = [["due_date", "<", operand]]
	assert validation._filters(filters, {"due_date"}, doctype) == filters


@pytest.mark.parametrize(("fieldtype", "operand"), [("Datetime", None), ("Date", "today")])
def test_relative_date_filter_rejects_unsupported_inputs(fieldtype, operand):
	doctype = {"fields": [{"fieldname": "due_date", "fieldtype": fieldtype}]}
	with pytest.raises(contracts.ContractError, match="before_today requires"):
		validation._filters([["due_date", "before_today", operand]], {"due_date"}, doctype)


def test_relative_date_filter_stays_declarative():
	doctype = {"fields": [{"fieldname": "due_date", "fieldtype": "Date"}]}
	filters = [["due_date", "before_today", None]]
	assert validation._filters(filters, {"due_date"}, doctype) == filters


def test_workspace_routes_relative_reports_to_the_shared_page(monkeypatch):
	monkeypatch.setattr(apply, "frappe", SimpleNamespace(get_doc=lambda doc: doc))
	relative = {"name": "Overdue & Open", "filters": [["due_date", "before_today", None]]}
	static = {"name": "Open Loans", "filters": [["status", "=", "On Loan"]]}
	workspace = apply._workspace(
		{"title": "Library", "role": "Librarian", "doctypes": [], "reports": [relative, static]}
	)
	assert workspace["shortcuts"][0] == {
		"label": "Overdue & open",
		"type": "URL",
		"url": "/desk/huf_relative_report?report_id=Overdue+%26+Open",
		"icon": "alarm-clock",
	}
	assert workspace["shortcuts"][1]["type"] == "Report"
	assert [link["link_to"] for link in workspace["links"]] == ["Open Loans"]


@pytest.mark.parametrize(("default", "expected"), [(True, "1"), (False, "0"), (1, "1"), (0, "0")])
def test_check_defaults_use_native_frappe_values(persistence_boundary, default, expected):
	spec = _blueprint(
		[
			{
				"name": "Borrower",
				"fields": [
					{"label": "Active", "fieldname": "active", "fieldtype": "Check", "default": default}
				],
			}
		]
	)
	blueprint = validation.validate_blueprint(spec)
	apply._doc_type(blueprint["doctypes"][0], blueprint["role"], blueprint["title"])
	doc = persistence_boundary.call_args.args[0]
	assert doc["fields"][0]["default"] == expected


def test_native_report_uses_the_timespan_selector(persistence_boundary):
	filters = [["due_date", "timespan", "this week"], ["status", "=", "Issued"]]
	apply._report(
		{"name": "Due This Week", "doctype": "Loan", "columns": ["due_date"], "filters": filters},
		"Staff",
		"Library",
	)
	settings = json.loads(persistence_boundary.call_args.args[0]["json"])
	assert settings["filters"] == [
		["Loan", "due_date", "Timespan", "this week"],
		["Loan", "status", "=", "Issued"],
	]
	assert filters[0][1] == "timespan"


def test_title_equal_to_a_doctype_name_is_rejected_before_any_insert(persistence_boundary):
	# "Workshop Equipment" app with a "Workshop Equipment" DocType failed half-applied
	get_doc = persistence_boundary
	spec = _blueprint([_doctype("Workshop Equipment")])
	(spec["args"]["blueprint"] if "args" in spec else spec)["title"] = "Workshop Equipment"
	with pytest.raises(contracts.ContractError, match="must differ from every DocType name"):
		apply.apply_blueprint(spec)
	get_doc.assert_not_called()


@pytest.mark.parametrize("operand", ["", "null", " None ", [], None])
def test_before_today_blank_operand_is_normalized_to_null(operand):
	from huf.ai.deskai.app_builder.schema import normalize_blueprint

	spec = {"reports": [{"filters": [["due_date", "before_today", operand], ["status", "=", "Open"]]}]}
	assert normalize_blueprint(spec)["reports"][0]["filters"] == [["due_date", "before_today", None], ["status", "=", "Open"]]
	missing = {"reports": [{"filters": [["due_date", "before_today"]]}]}
	assert normalize_blueprint(missing)["reports"][0]["filters"] == [["due_date", "before_today", None]]
