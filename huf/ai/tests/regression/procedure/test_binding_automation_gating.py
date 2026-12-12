# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Binding and automation gating of write procedures (I8) (R4 #4, #5)."""

from __future__ import annotations

import types

import frappe
import pytest

from huf.ai.automation import runner
from huf.ai.graph import procedure_binding
from huf.huf.doctype.agent_procedure_binding import agent_procedure_binding as binding_mod
from huf.huf.doctype.automation import automation as automation_mod

from ._fakes import ThrowError, block_network, install_cache, install_db, install_throw


def _proc(**kw):
	base = dict(
		procedure_id="p", version=1, is_read_only=1, status="Active", approval_status="Not Requested",
		procedure_name="P", input_schema="{}",
	)
	base.update(kw)
	return types.SimpleNamespace(get=lambda k, d=None: base.get(k, d), **base)


def _getter(rows):
	def get_value(doctype, name, fields=None, as_dict=False, **_k):
		row = rows.get(name)
		if row is None:
			return None
		if isinstance(fields, (list, tuple)):
			return row
		return getattr(row, fields)

	return get_value


@pytest.fixture(autouse=True)
def _env(monkeypatch):
	block_network(monkeypatch)
	install_throw(monkeypatch)
	install_cache(monkeypatch)
	for mod in (binding_mod, automation_mod):
		monkeypatch.setattr(mod, "_", lambda m, *a, **k: m)


# -- Agent Procedure Binding -----------------------------------------------------------------


def _binding(enabled=1, procedure="P-v1"):
	b = binding_mod.AgentProcedureBinding.__new__(binding_mod.AgentProcedureBinding)
	b.__dict__.update(enabled=enabled, procedure=procedure, procedure_id=None, version=None)
	return b


def test_binding_to_missing_procedure_is_rejected(monkeypatch):
	install_db(monkeypatch, get_value=_getter({}))
	with pytest.raises(ThrowError):
		_binding()._denormalize_from_procedure()


def test_binding_without_procedure_is_rejected(monkeypatch):
	install_db(monkeypatch, get_value=_getter({}))
	with pytest.raises(ThrowError):
		_binding(procedure="")._denormalize_from_procedure()


def test_binding_denormalises_id_and_version(monkeypatch):
	install_db(monkeypatch, get_value=_getter({"P-v1": _proc(version=3)}))
	b = _binding()
	b._denormalize_from_procedure()
	assert (b.procedure_id, b.version) == ("p", 3)


@pytest.mark.parametrize("approval", ["Not Requested", "Pending Review", "Rejected"])
def test_enabling_unapproved_write_procedure_is_refused(approval):
	with pytest.raises(ThrowError):
		_binding()._guard_read_only(_proc(is_read_only=0, approval_status=approval))


def test_enabling_approved_write_procedure_is_allowed():
	_binding()._guard_read_only(_proc(is_read_only=0, approval_status="Approved"))


def test_read_only_procedure_binds_without_approval():
	_binding()._guard_read_only(_proc(is_read_only=1))


def test_disabled_binding_of_unapproved_write_is_allowed():
	_binding(enabled=0)._guard_read_only(_proc(is_read_only=0))


# -- Exposure at tool-build time -------------------------------------------------------------


def _expose(monkeypatch, procs, binding_rows):
	monkeypatch.setattr(frappe, "get_all", lambda *a, **k: binding_rows)
	monkeypatch.setattr(procedure_binding, "get_binding_cap", lambda: 10)
	install_db(monkeypatch, get_value=_getter(procs))
	return procedure_binding.get_bound_procedures_for_agent("agent-1")


def _brow(name="B1", procedure="P-v1"):
	return types.SimpleNamespace(
		name=name, procedure=procedure, procedure_id="p", priority=1, fallback_enabled=0,
		get=lambda k, d=None: 0 if k == "fallback_enabled" else d,
	)


def test_read_only_binding_is_exposed(monkeypatch):
	out = _expose(monkeypatch, {"P-v1": _proc()}, [_brow()])
	assert [b.procedure for b in out] == ["P-v1"]


def test_unapproved_write_binding_is_not_exposed(monkeypatch):
	assert _expose(monkeypatch, {"P-v1": _proc(is_read_only=0)}, [_brow()]) == []


def test_binding_to_deleted_procedure_is_skipped(monkeypatch):
	assert _expose(monkeypatch, {}, [_brow()]) == []


def test_no_agent_returns_empty():
	assert procedure_binding.get_bound_procedures_for_agent("") == []


def test_binding_cap_is_applied(monkeypatch):
	monkeypatch.setattr(frappe, "get_all", lambda *a, **k: [_brow(f"B{i}", f"P{i}-v1") for i in range(3)])
	monkeypatch.setattr(procedure_binding, "get_binding_cap", lambda: 2)
	install_db(monkeypatch, get_value=_getter({f"P{i}-v1": _proc() for i in range(3)}))
	assert len(procedure_binding.get_bound_procedures_for_agent("a")) == 2


@pytest.mark.xfail(strict=True, reason="BUG R4#5: Approved write procedures are bindable but never exposed")
def test_approved_write_binding_is_exposed(monkeypatch):
	procs = {"P-v1": _proc(is_read_only=0, approval_status="Approved")}
	assert len(_expose(monkeypatch, procs, [_brow()])) == 1


@pytest.mark.xfail(strict=True, reason="BUG R4#5: archived/disabled procedures are still exposed (status ignored)")
def test_archived_procedure_is_not_exposed(monkeypatch):
	assert _expose(monkeypatch, {"P-v1": _proc(status="Archived")}, [_brow()]) == []


# -- Automation -> procedure gating ----------------------------------------------------------


def _automation(**kw):
	a = automation_mod.Automation.__new__(automation_mod.Automation)
	a.__dict__.update(dict(target_type="Agent Procedure", procedure="P-v1", agent=None, status="Active", action_type=None))
	a.__dict__.update(kw)
	return a


def test_active_automation_needs_existing_procedure(monkeypatch):
	install_db(monkeypatch, get_value=_getter({}))
	with pytest.raises(ThrowError):
		_automation()._validate_target()


@pytest.mark.parametrize("status", ["Draft", "Archived", "Disabled"])
def test_active_automation_rejects_non_runnable_procedure_status(monkeypatch, status):
	install_db(monkeypatch, get_value=_getter({"P-v1": _proc(status=status)}))
	with pytest.raises(ThrowError):
		_automation()._validate_target()


@pytest.mark.parametrize("status", ["Testing", "Active"])
def test_active_automation_accepts_runnable_read_only_procedure(monkeypatch, status):
	install_db(monkeypatch, get_value=_getter({"P-v1": _proc(status=status)}))
	_automation()._validate_target()


def test_draft_automation_may_target_draft_procedure(monkeypatch):
	install_db(monkeypatch, get_value=_getter({"P-v1": _proc(status="Draft")}))
	_automation(status="Draft")._validate_target()


def test_automation_cannot_target_both_agent_and_procedure(monkeypatch):
	with pytest.raises(ThrowError):
		_automation(agent="A")._validate_target()
	with pytest.raises(ThrowError):
		_automation(target_type="Agent", agent="A")._validate_target()


@pytest.mark.xfail(strict=True, reason="BUG R4#4: automation save accepts unapproved write procedure (I8 bypass)")
def test_active_automation_rejects_unapproved_write_procedure(monkeypatch):
	install_db(monkeypatch, get_value=_getter({"P-v1": _proc(status="Testing", is_read_only=0)}))
	with pytest.raises(ThrowError):
		_automation()._validate_target()


@pytest.mark.xfail(strict=True, reason="BUG R4#4: runner does not re-check procedure status at fire time")
def test_runner_refuses_procedure_archived_after_activation(monkeypatch):
	import huf.ai.graph.procedure_runtime as rt
	import huf.ai.observability.propagation as prop

	fired = []
	monkeypatch.setattr(rt, "run_agent_procedure_run", lambda name: fired.append(name) or types.SimpleNamespace(
		status="success", output=None, error=None))
	monkeypatch.setattr(prop, "child_ids", lambda: {})
	monkeypatch.setattr(runner, "_update_automation_bookkeeping", lambda *a, **k: None)
	monkeypatch.setattr(runner, "_update_trigger_bookkeeping", lambda *a, **k: None)
	monkeypatch.setattr(frappe, "log_error", lambda *a, **k: None)
	monkeypatch.setattr(frappe, "get_traceback", lambda: "tb")
	install_db(monkeypatch, get_value=_getter({"P-v1": _proc(status="Archived")}), commit=lambda: None)
	run = types.SimpleNamespace(name="RUN-1", insert=lambda **k: None)
	monkeypatch.setattr(frappe, "get_doc", lambda *a, **k: run)
	auto = types.SimpleNamespace(name="AUTO-1", procedure="P-v1")
	runner._execute_procedure(auto, None, {}, commit=False)
	assert fired == []
