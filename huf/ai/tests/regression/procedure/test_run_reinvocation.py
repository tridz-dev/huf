# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""run_agent_procedure_run driven with fakes: lease refusal, re-invocation, approval pause (R4 #3)."""

from __future__ import annotations

import json
import types

import frappe
import frappe.utils
import pytest

import huf.ai.graph.permissions as perms
import huf.ai.graph.validator as validator
import huf.ai.tools.invocation as tool_inv
import huf.ai.transaction as txn
from huf.ai.graph import procedure_runtime as rt
from huf.ai.procedure import lock
from huf.ai.procedure.versioning import ProcedureTamperError, compute_fingerprint

from ._fakes import FakeCache, block_network, install_cache, install_db


class Row(types.SimpleNamespace):
	pass


class FakeRun:
	def __init__(self, graph, status="Queued", fingerprint=None):
		self.name = "RUN-1"
		self.procedure = "P-v1"
		self.procedure_id = "p"
		self.agent_run = None
		self.pinned_definition_json = json.dumps(graph)
		self.pinned_fingerprint = fingerprint
		self.input_payload = "{}"
		self.status = status
		self.error = None
		self.output_payload = None
		self.steps = []
		self.saves = 0

	def append(self, _table, _vals):
		row = Row(node_id=None, status=None)
		self.steps.append(row)
		return row

	def save(self, **_k):
		self.saves += 1


def _graph(*, read_first=True):
	def call(i, tool, nxt, recovery=None, **inp):
		cfg = {"tool_id": tool, "input": inp}
		if recovery:
			cfg["recovery"] = recovery
		return {"id": i, "type": "tool.call", "config": cfg, "next": nxt}

	nodes = [
		call("r", "read_thing", "w"),
		call("w", "create_todo", "out", recovery="resume", idempotency_key="K-1"),
		{"id": "out", "type": "output", "config": {"value": {"$from": "w"}}},
	]
	return {
		"schema_version": "1.0.0", "profile": "procedure", "entry": "r",
		"contract": {
			"input_schema": {}, "output_schema": {}, "applies_when": [],
			"permission_envelope": {"read": [], "write": ["ToDo"], "http": "none", "code": "none"},
			"limits": {"max_nodes": 50, "max_writes": 10, "max_external_calls": 20, "fail_closed": True},
		},
		"nodes": nodes,
	}


class World:
	"""Wires every frappe-facing seam the runner touches to in-memory fakes."""

	def __init__(self, monkeypatch, graph, status="Queued", fingerprint=None):
		block_network(monkeypatch)
		self.cache = install_cache(monkeypatch, FakeCache())
		self.run = FakeRun(graph, status, fingerprint)
		self.calls = []
		self.pending = False
		monkeypatch.setattr(frappe, "get_doc", lambda *a, **k: self.run)
		monkeypatch.setattr(frappe, "session", types.SimpleNamespace(user="u@x"), raising=False)
		monkeypatch.setattr(frappe, "defaults", types.SimpleNamespace(get_user_default=lambda k: None), raising=False)
		install_db(monkeypatch, get_value=lambda *a, **k: 0)
		monkeypatch.setattr(frappe.utils, "now_datetime", lambda: "NOW")
		monkeypatch.setattr(txn, "commit_if_background", lambda: None)
		monkeypatch.setattr(perms, "authorize_tool_call", lambda **k: None)
		monkeypatch.setattr(
			perms, "default_tool_classifier",
			lambda t: types.SimpleNamespace(ptype="create" if t == "create_todo" else "read", doctype="ToDo", recovery_guarantee=None),
		)
		monkeypatch.setattr(
			validator, "validate_procedure_graph",
			lambda g, classify_tool=None: types.SimpleNamespace(ok=True, errors=[], envelope=g["contract"]["permission_envelope"]),
		)
		monkeypatch.setattr(tool_inv, "invoke_tool_sync", self._invoke)

	def _invoke(self, tool_id, args, ctx=None, telemetry=False):
		self.calls.append(tool_id)
		if tool_id == "create_todo" and self.pending:
			res = {"success": True, "status": "Pending Approval", "approval": "AEA-1"}
		else:
			res = {"ok": tool_id}
		return types.SimpleNamespace(success=True, result=res, error=None)

	def go(self):
		return rt.run_agent_procedure_run("RUN-1")


def test_fresh_run_completes_once(monkeypatch):
	w = World(monkeypatch, _graph())
	out = w.go()
	assert out.status == rt.ProcedureOutcome.SUCCESS
	assert w.run.status == "Completed" and w.calls == ["read_thing", "create_todo"]
	assert [s.node_id for s in w.run.steps] == ["r", "w", "out"]


def test_lease_held_elsewhere_refuses_without_side_effects(monkeypatch):
	w = World(monkeypatch, _graph())
	assert lock.acquire_run_lock("RUN-1")
	with pytest.raises(rt.ProcedureExecutionError):
		w.go()
	assert w.calls == [] and w.run.steps == []


def test_lease_released_after_run(monkeypatch):
	w = World(monkeypatch, _graph())
	w.go()
	assert lock.acquire_run_lock("RUN-1")


def test_tampered_pinned_definition_fails_closed_before_any_tool(monkeypatch):
	g = _graph()
	w = World(monkeypatch, g, fingerprint=compute_fingerprint(g))
	w.run.pinned_definition_json = json.dumps({**g, "entry": "w"})
	with pytest.raises(ProcedureTamperError):
		w.go()
	assert w.calls == []


def test_pending_tool_confirmation_pauses_run_and_skips_downstream(monkeypatch):
	w = World(monkeypatch, _graph())
	w.pending = True
	out = w.go()
	assert w.run.status == "Paused" and out.status != rt.ProcedureOutcome.SUCCESS
	err = json.loads(w.run.error)
	assert err["approval"] == "AEA-1" and err["node_id"] == "w"
	assert "out" not in [s.node_id for s in w.run.steps]  # nothing downstream pretended to run
	assert w.run.output_payload is None
	assert "approval AEA-1".split()[1] in "".join(json.loads(w.run.safe_recovery_actions))


def test_paused_run_releases_lease_so_it_can_resume(monkeypatch):
	w = World(monkeypatch, _graph())
	w.pending = True
	w.go()
	assert lock.acquire_run_lock("RUN-1")


def test_resume_after_approval_completes_run(monkeypatch):
	w = World(monkeypatch, _graph())
	w.pending = True
	w.go()
	w.pending = False
	out = w.go()
	assert out.status == rt.ProcedureOutcome.SUCCESS and w.run.status == "Completed"


def test_resume_skips_already_completed_steps(monkeypatch):
	w = World(monkeypatch, _graph())
	w.pending = True
	w.go()
	w.pending = False
	w.go()
	assert w.calls.count("read_thing") == 1
	ids = [s.node_id for s in w.run.steps]
	assert len(ids) == len(set(ids))


def test_lost_lease_aborts_the_run_before_the_next_tool_call(monkeypatch):
	w = World(monkeypatch, _graph())
	invoke = w._invoke

	def steal_lease_after_first_tool(tool_id, args, ctx=None, telemetry=False):
		res = invoke(tool_id, args, ctx, telemetry)
		w.cache._data.clear()  # the lease expired and was taken over while the tool was running
		return res

	monkeypatch.setattr(tool_inv, "invoke_tool_sync", steal_lease_after_first_tool)
	with pytest.raises(rt.ProcedureExecutionError, match="lost its lease"):
		w.go()
	assert w.calls == ["read_thing"]  # create_todo (the write) must never have run
	assert w.run.status != "Completed"


def test_lost_lease_before_any_tool_runs_no_tools(monkeypatch):
	w = World(monkeypatch, _graph())
	monkeypatch.setattr(lock, "extend_run_lock", lambda *a, **k: False)
	with pytest.raises(rt.ProcedureExecutionError, match="lost its lease"):
		w.go()
	assert w.calls == []


@pytest.mark.parametrize("status", ["Completed", "Cancelled"])
def test_terminal_run_reinvocation_is_a_noop(monkeypatch, status):
	w = World(monkeypatch, _graph(), status=status)
	w.go()
	assert w.calls == []
	assert w.run.status == status
