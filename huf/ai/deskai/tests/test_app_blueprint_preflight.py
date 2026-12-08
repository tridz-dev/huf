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
