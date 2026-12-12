# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Write-procedure approval gate (I8): who may flip approval_status (R4 #1, #7)."""

from __future__ import annotations

import json
import types
from pathlib import Path

import frappe
import pytest

from huf.ai.procedure import approval_api

from ._fakes import ThrowError, block_network, install_db, install_session, install_throw


class FakeProc:
	def __init__(self, name="P-v1", is_read_only=0, approval_status="Not Requested"):
		self.name = name
		self.is_read_only = is_read_only
		self.approval_status = approval_status
		self.approved_by = None
		self.approved_at = None
		self.approval_note = None
		self.saves = 0

	def save(self, ignore_permissions=False):
		self.saves += 1
		self.ignore_permissions = ignore_permissions


@pytest.fixture(autouse=True)
def _env(monkeypatch):
	block_network(monkeypatch)
	install_throw(monkeypatch)
	monkeypatch.setattr(approval_api, "_", lambda m, *a, **k: m)
	monkeypatch.setattr(approval_api, "now_datetime", lambda: "NOW")
	install_db(monkeypatch, exists=lambda dt, name: name != "MISSING")


@pytest.fixture
def proc(monkeypatch):
	p = FakeProc()
	monkeypatch.setattr(frappe, "get_doc", lambda *a, **k: p)
	return p


def _as(monkeypatch, user, roles, can_read=True):
	install_session(monkeypatch, user, roles)
	monkeypatch.setattr(frappe, "has_permission", lambda *a, **k: can_read)


def test_non_manager_cannot_approve_or_reject(monkeypatch, proc):
	_as(monkeypatch, "u@x", ["Huf User"])
	for flag in (True, False):
		with pytest.raises(frappe.PermissionError):
			approval_api.approve_procedure("P-v1", approve=flag)
	assert proc.approval_status == "Not Requested" and proc.saves == 0


@pytest.mark.parametrize("role", ["System Manager", "Huf Manager"])
def test_managers_approve_and_stamp(monkeypatch, proc, role):
	_as(monkeypatch, "boss@x", [role])
	res = approval_api.approve_procedure("P-v1", approve=True, note="ok")
	assert res["approval_status"] == "Approved" and res["changed"] is True
	assert (proc.approved_by, proc.approved_at, proc.approval_note) == ("boss@x", "NOW", "ok")
	assert proc.ignore_permissions is True


def test_huf_admin_and_viewer_roles_are_not_approvers(monkeypatch, proc):
	for roles in (["Huf Admin"], ["Huf Viewer"]):
		_as(monkeypatch, "u@x", roles)
		with pytest.raises(frappe.PermissionError):
			approval_api.approve_procedure("P-v1")


def test_reject_sets_rejected_and_string_false_is_parsed(monkeypatch, proc):
	_as(monkeypatch, "boss@x", ["Huf Manager"])
	res = approval_api.approve_procedure("P-v1", approve="false")
	assert res["approval_status"] == "Rejected"


def test_reapprove_is_noop(monkeypatch, proc):
	_as(monkeypatch, "boss@x", ["Huf Manager"])
	proc.approval_status = "Approved"
	res = approval_api.approve_procedure("P-v1", approve=True)
	assert res["changed"] is False and proc.saves == 0


def test_approving_after_rejection_overrides(monkeypatch, proc):
	_as(monkeypatch, "boss@x", ["Huf Manager"])
	proc.approval_status = "Rejected"
	assert approval_api.approve_procedure("P-v1", approve=True)["approval_status"] == "Approved"


def test_reject_after_approved_revokes(monkeypatch, proc):
	_as(monkeypatch, "boss@x", ["Huf Manager"])
	proc.approval_status = "Approved"
	assert approval_api.approve_procedure("P-v1", approve=False)["approval_status"] == "Rejected"


def test_read_only_procedure_has_nothing_to_approve(monkeypatch, proc):
	_as(monkeypatch, "boss@x", ["Huf Manager"])
	proc.is_read_only = 1
	with pytest.raises(ThrowError):
		approval_api.approve_procedure("P-v1")
	with pytest.raises(ThrowError):
		approval_api.request_procedure_approval("P-v1")


def test_missing_or_blank_procedure_rejected(monkeypatch, proc):
	_as(monkeypatch, "boss@x", ["Huf Manager"])
	for name in ("MISSING", ""):
		with pytest.raises(ThrowError):
			approval_api.approve_procedure(name)


def test_manager_check_precedes_procedure_lookup(monkeypatch, proc):
	"""A non-manager must get PermissionError, not an existence oracle."""
	_as(monkeypatch, "u@x", ["Huf User"])
	with pytest.raises(frappe.PermissionError):
		approval_api.approve_procedure("MISSING")


def test_request_needs_read_permission(monkeypatch, proc):
	_as(monkeypatch, "u@x", [], can_read=False)
	with pytest.raises(frappe.PermissionError):
		approval_api.request_procedure_approval("P-v1")


def test_request_moves_to_pending_and_never_approves(monkeypatch, proc):
	_as(monkeypatch, "u@x", ["Huf User"])
	res = approval_api.request_procedure_approval("P-v1")
	assert res["approval_status"] == "Pending Review" and proc.approved_by is None


def test_request_on_approved_is_noop(monkeypatch, proc):
	_as(monkeypatch, "u@x", ["Huf User"])
	proc.approval_status = "Approved"
	res = approval_api.request_procedure_approval("P-v1")
	assert res["changed"] is False and proc.saves == 0


def test_reader_cannot_erase_a_rejection(monkeypatch, proc):
	_as(monkeypatch, "viewer@x", ["Huf Viewer"])
	proc.approval_status = "Rejected"
	try:
		approval_api.request_procedure_approval("P-v1")
	except (frappe.PermissionError, ThrowError):
		pass
	assert proc.approval_status == "Rejected"


def test_approval_status_not_directly_writable_by_authors():
	dt = Path(__file__).parents[3].parent / "huf" / "doctype" / "agent_procedure" / "agent_procedure.json"
	meta = json.loads(dt.read_text())
	field = next(f for f in meta["fields"] if f["fieldname"] == "approval_status")
	creators = {p["role"] for p in meta["permissions"] if p.get("create")}
	protected = bool(field.get("read_only")) or int(field.get("permlevel") or 0) > 0
	assert protected or "Huf User" not in creators


# -- doctype-level guard (AgentProcedure._guard_approval_fields): the insert/save path itself ----------------

def _guard(monkeypatch, user_roles, *, new, changed=(), status="Not Requested", ignore=False, flags=None):
	from huf.huf.doctype.agent_procedure import agent_procedure as mod

	install_session(monkeypatch, "u@x", user_roles)
	monkeypatch.setattr(mod, "_", lambda m, *a, **k: m)
	monkeypatch.setattr(
		frappe, "flags", types.SimpleNamespace(in_install=False, in_migrate=False, **(flags or {})), raising=False
	)
	doc = types.SimpleNamespace(
		approval_status=status, approval_note=None, approved_by=None, approved_at=None,
		flags=types.SimpleNamespace(ignore_permissions=ignore),
		is_new=lambda: new, has_value_changed=lambda f: f in changed,
	)
	doc.get = lambda f: getattr(doc, f, None)
	mod.AgentProcedure._guard_approval_fields(doc)


def test_guard_blocks_user_inserting_an_already_approved_procedure(monkeypatch):
	with pytest.raises(frappe.PermissionError):
		_guard(monkeypatch, ["Huf User"], new=True, status="Approved")


def test_guard_blocks_user_changing_approval_status_on_save(monkeypatch):
	with pytest.raises(frappe.PermissionError):
		_guard(monkeypatch, ["Huf User"], new=False, changed=("approval_status",), status="Approved")


def test_guard_allows_plain_insert_manager_and_api_paths(monkeypatch):
	_guard(monkeypatch, ["Huf User"], new=True)  # untouched approval state
	_guard(monkeypatch, ["Huf User"], new=False)  # nothing changed
	_guard(monkeypatch, ["System Manager"], new=False, changed=("approval_status",), status="Approved")
	_guard(monkeypatch, ["Huf User"], new=False, changed=("approval_status",), status="Approved", ignore=True)
