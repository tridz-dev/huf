"""app_access endpoint: stored-plan DocTypes, never client-sent."""

# ruff: noqa: S101

import json
from types import SimpleNamespace
from unittest.mock import Mock

import frappe
import pytest

if isinstance(frappe.whitelist, Mock):
	frappe.whitelist = lambda **kwargs: lambda function: function

from huf.ai.deskai.studio_authoring import access


def _fake(monkeypatch, user="reader@example.com", readable=("Book",), spec=None, created="2026-01-01"):
	row = None if spec is None else {"spec": json.dumps(spec), "app_creation": created}

	def get_value(doctype, name, fields=None, as_dict=False):
		return created if doctype == "Studio App" else row

	fake = SimpleNamespace(
		db=SimpleNamespace(get_value=get_value),
		session=SimpleNamespace(user=user),
		has_permission=lambda doctype, ptype="read": doctype in readable,
	)
	monkeypatch.setattr(access, "frappe", fake)
	monkeypatch.setattr(access, "_role_hint", lambda spec, missing: "Librarian")


def test_reader_can_read(monkeypatch):
	_fake(monkeypatch, spec={"doctypes": ["Book"]})
	assert access.app_access("library") == {"can_read": True, "missing_role_hint": None, "guest": False}


def test_user_without_read_on_a_bound_doctype_gets_hint(monkeypatch):
	_fake(monkeypatch, readable=("Book",), spec={"doctypes": ["Book", "Loan"]})
	assert access.app_access("library") == {"can_read": False, "missing_role_hint": "Librarian", "guest": False}


def test_guest_is_denied_without_hint(monkeypatch):
	_fake(monkeypatch, user="Guest", readable=("Book",), spec={"doctypes": ["Book"]})
	assert access.app_access("library") == {"can_read": False, "missing_role_hint": None, "guest": True}


@pytest.mark.parametrize("app", [None, "", 5, "other"])
def test_unknown_app_or_replaced_spec_is_not_gated(monkeypatch, app):
	_fake(monkeypatch, spec=None)
	assert access.app_access(app)["can_read"] is True


def test_spec_from_a_replaced_app_is_ignored(monkeypatch):
	row = {"spec": json.dumps({"doctypes": ["Loan"]}), "app_creation": "2025-01-01"}
	_fake(monkeypatch, spec={"doctypes": ["Loan"]}, created="2026-01-01")
	monkeypatch.setattr(access.frappe.db, "get_value", lambda d, n, f=None, as_dict=False: "2026-01-01" if d == "Studio App" else row)
	assert access.app_access("library")["can_read"] is True


def test_endpoint_takes_only_the_app_name():
	import inspect

	assert list(inspect.signature(access.app_access).parameters) == ["app"]
