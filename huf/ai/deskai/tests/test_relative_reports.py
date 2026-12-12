"""Unit tests for declarative report persistence and permission checked reads."""

# ruff: noqa: S101

import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from huf.ai.deskai import contracts
from huf.ai.deskai.app_builder import relative_reports as reports


def _definition(name="Past Due"):
	return {
		"name": name,
		"doctype": "Library Item",
		"columns": ["title", "due_date"],
		"filters": [["due_date", "before_today", None]],
	}


def test_storage_is_unsaved_app_owned_relative_report(monkeypatch):
	get_doc = Mock(return_value="report-doc")
	monkeypatch.setattr(reports, "frappe", SimpleNamespace(get_doc=get_doc, as_json=json.dumps))

	assert reports.persist_relative_report(_definition(), "Librarian") == "report-doc"
	doc = get_doc.call_args.args[0]
	assert doc["doctype"] == "Huf Relative Report"
	assert doc["report_name"] == "Past Due"
	assert doc["source_doctype"] == "Library Item"
	assert doc["role"] == "Librarian"
	assert doc["disabled"] == 0
	assert json.loads(doc["columns"]) == ["title", "due_date"]
	assert json.loads(doc["filters"]) == [["due_date", "before_today", None]]


@pytest.fixture
def report_boundary(monkeypatch):
	field_defs = {
		"title": SimpleNamespace(fieldname="title", fieldtype="Data", hidden=0, mask=0),
		"due_date": SimpleNamespace(fieldname="due_date", fieldtype="Date", hidden=0, mask=0),
		"secret": SimpleNamespace(fieldname="secret", fieldtype="Data", hidden=0, mask=1),
	}
	meta = SimpleNamespace(
		fields=list(field_defs.values()),
		get_field=lambda fieldname: field_defs.get(fieldname),
		get_permitted_fieldnames=lambda **kwargs: {"title", "due_date", "secret"},
	)
	report = SimpleNamespace(
		name="Past Due",
		report_name="Past Due",
		source_doctype="Library Item",
		role="Librarian",
		disabled=0,
		columns=json.dumps(["title", "due_date"]),
		filters=json.dumps([["title", "!=", "Returned"], ["due_date", "before_today", None]]),
	)
	get_list = Mock(return_value=[{"title": "A"}, {"title": "B"}, {"title": "C"}])
	frappe_stub = SimpleNamespace(
		get_doc=lambda *args: report,
		has_permission=lambda *args, **kwargs: True,
		get_roles=lambda: ["Librarian"],
		get_meta=lambda source: meta,
		get_list=get_list,
		parse_json=json.loads,
		session=SimpleNamespace(user="librarian@example.com"),
		throw=lambda message, exc: (_ for _ in ()).throw(exc(message)),
		PermissionError=PermissionError,
	)
	monkeypatch.setattr(reports, "frappe", frappe_stub)
	monkeypatch.setattr(reports, "_today", lambda: date(2026, 12, 8))
	return report, get_list


def test_endpoint_enforces_null_exclusion_and_bounded_pagination(report_boundary):
	_, get_list = report_boundary
	result = reports.get_relative_report("Past Due", start=5, page_length=2)
	assert result == {
		"report_id": "Past Due",
		"columns": ["title", "due_date"],
		"rows": [{"title": "A"}, {"title": "B"}],
		"start": 5,
		"page_length": 2,
		"has_more": True,
	}
	assert get_list.call_args.args == ("Library Item",)
	assert get_list.call_args.kwargs["filters"] == [
		["title", "!=", "Returned"],
		["due_date", "is", "set"],
		["due_date", "<", "2026-12-08"],
	]
	assert get_list.call_args.kwargs["order_by"] == "modified desc, name asc"
	assert get_list.call_args.kwargs["limit_page_length"] == 3


def test_endpoint_rejects_masked_fields_even_when_only_predicate(report_boundary):
	report, get_list = report_boundary
	report.filters = json.dumps([["secret", "=", "x"]])
	with pytest.raises(PermissionError, match="fields"):
		reports.get_relative_report("Past Due")
	get_list.assert_not_called()


def test_endpoint_rejects_disabled_and_wrong_role(report_boundary):
	report, get_list = report_boundary
	report.disabled = 1
	with pytest.raises(contracts.ContractError, match="unavailable"):
		reports.get_relative_report("Past Due")
	report.disabled = 0
	report.role = "Other"
	with pytest.raises(PermissionError, match="permission"):
		reports.get_relative_report("Past Due")
	get_list.assert_not_called()


@pytest.mark.parametrize(("start", "page_length"), [(-1, 10), (0, 101), (1.5, 10)])
def test_endpoint_rejects_unbounded_or_invalid_pagination(report_boundary, start, page_length):
	with pytest.raises(contracts.ContractError):
		reports.get_relative_report("Past Due", start=start, page_length=page_length)
