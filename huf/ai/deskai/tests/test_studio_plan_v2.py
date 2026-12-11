"""Closed contract tests for the typed book lending Studio plan."""

# ruff: noqa: S101

from types import SimpleNamespace

import pytest

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring import validator
from huf.ai.deskai.studio_authoring.plan import validate_plan

FIELDS = {
	"Book": ["title", "author", "status"],
	"Borrower": ["full_name", "email"],
	"Loan": ["book", "borrower", "issued_on", "due_date", "returned_on", "status"],
}


def _plan():
	return {
		"version": 2,
		"app": {"title": "Library", "slug": "library", "show_on_desktop": True},
		"pages": [{"id": "loans", "title": "Loans", "route": "/", "guest_access": False, "layout": [
			{"kind": "heading", "text": "Book loans"},
			{"kind": "record_list", "binding": "open_loans"},
			{"kind": "action_button", "action": "issue_book"},
		]}],
		"bindings": [{"id": "open_loans", "kind": "document_list", "doctype": "Loan", "fields": ["book", "borrower", "due_date"], "filters": [["status", "=", "Issued"]], "sort": {"field": "due_date", "order": "ASC"}, "limit": 20}],
		"actions": [{"id": "issue_book", "kind": "issue_book", "doctype": "Loan", "fields": ["book", "borrower", "issued_on", "due_date"]}],
	}


def _frappe_mock():
	return SimpleNamespace(
		db=SimpleNamespace(exists=lambda doctype, name: name in FIELDS),
		has_permission=lambda doctype, permission: permission in {"read", "write"},
		get_meta=lambda doctype: SimpleNamespace(fields=[SimpleNamespace(fieldname=name, fieldtype="Data") for name in FIELDS[doctype]]),
		get_permitted_fields=lambda doctype: FIELDS[doctype],
	)


def test_v2_normalizes_book_lending_plan_and_resolves_references(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	result = validate_plan(_plan())
	assert result["version"] == 2
	assert result["pages"][0]["layout"][1] == {"kind": "record_list", "binding": "open_loans"}
	assert result["actions"][0]["kind"] == "issue_book"
	assert result["pages"][0]["layout"][2]["action"] == "issue_book"


@pytest.mark.parametrize("mutate, message", [
	(lambda p: p["pages"][0]["layout"].append({"kind": "action_button", "action": "arbitrary.api"}), "unknown typed action"),
	(lambda p: p["bindings"][0].update(fields=["secret_field"]), "unavailable or not readable"),
	(lambda p: p["pages"][0].update(route="/bad/route"), "pages\\[0\\].route: got '/bad/route'"),
	(lambda p: p["pages"][0]["layout"][0].update(script="alert(1)"), "layout\\[0\\]: unknown key 'script'; allowed: kind, text"),
	(lambda p: p["actions"][0].update(kind="call_api", method="frappe.client.insert"), "actions\\[0\\]: unknown key 'method'"),
	(lambda p: p["actions"][0].update(id="arbitrary"), "preset needs id"),
	(lambda p: p["bindings"][0].update(filters=[["status", "in", "Issued"]]), "filters\\[0\\]\\[2\\]: operator 'in' needs a list"),
])
def test_v2_rejects_untyped_or_invalid_references(monkeypatch, mutate, message):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	mutate(plan)
	with pytest.raises(ContractError, match=message):
		validate_plan(plan)


def test_v1_outline_remains_compatible():
	plan = {"title": "Library", "slug": "library", "pages": [{"title": "Home", "route": "/", "intro": "Books", "sections": [{"heading": "Loans", "body": "Issue and return books"}]}]}
	assert validate_plan(plan)["slug"] == "library"


def test_guest_page_cannot_bind_borrower_records(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	plan["pages"][0]["guest_access"] = True
	with pytest.raises(ContractError, match="Guest pages"):
		validate_plan(plan)


def test_guest_page_cannot_render_lending_actions(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	plan["pages"][0]["guest_access"] = True
	plan["pages"][0]["layout"] = [{"kind": "action_button", "action": "issue_book"}]
	with pytest.raises(ContractError, match="Guest pages"):
		validate_plan(plan)


@pytest.mark.parametrize("fields", [None, ["due_date"], ["issued_on", "due_date"], ["borrower", "book", "issued_on", "due_date"]])
def test_issue_book_preset_normalizes_fields_seen_in_live_builds(monkeypatch, fields):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	plan["actions"][0].pop("fields")
	if fields is not None:
		plan["actions"][0]["fields"] = fields
	assert validate_plan(plan)["actions"][0]["fields"] == ["book", "borrower", "issued_on", "due_date"]


def test_preset_errors_name_the_fixed_fields(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	plan["actions"][0]["fields"] = ["title"]
	with pytest.raises(ContractError, match=r"fixed fields \['book', 'borrower', 'issued_on', 'due_date'\]"):
		validate_plan(plan)
	plan["actions"][0].pop("fields"); plan["actions"][0]["id"] = "issue_loan"
	with pytest.raises(ContractError, match="needs id 'issue_book'"):
		validate_plan(plan)


def test_binding_allows_standard_columns(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	plan["bindings"][0]["fields"] = ["name", "owner", "creation", "modified", "book"]
	result = validate_plan(plan)
	assert result["bindings"][0]["fields"] == ["name", "owner", "creation", "modified", "book"]


def test_unknown_field_error_lists_valid_fields_including_standard_columns(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	plan["bindings"][0]["fields"] = ["issue_date"]
	with pytest.raises(ContractError) as exc:
		validate_plan(plan)
	text = str(exc.value)
	assert "available: book, borrower, due_date, issued_on, returned_on, status, creation, modified, name, owner" in text


def test_standard_columns_not_allowed_in_action_presets(monkeypatch):
	monkeypatch.setattr(validator, "frappe", _frappe_mock())
	monkeypatch.setattr(validator, "_permitted_fields", lambda doctype: set(FIELDS[doctype]))
	plan = _plan()
	plan["actions"][0]["fields"] = ["name"]
	with pytest.raises(ContractError):
		validate_plan(plan)
