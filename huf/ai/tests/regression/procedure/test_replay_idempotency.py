# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Duplicate-write protection: idempotency keys, reservations, replay guard, re-run (R4 #3)."""

from __future__ import annotations

import types

import pytest

from huf.ai.graph import idempotency
from huf.ai.graph.executor import PinnedVersion
from huf.ai.graph.procedure_runtime import ProcedureOutcome, ToolInvocation, execute_procedure
from huf.ai.graph.replay.guard import RecoverySession, ReplayGuard

from ._fakes import FakeCache, block_network, install_cache

WRITE_TOOL = "create_todo"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
	block_network(monkeypatch)
	return install_cache(monkeypatch)


@pytest.fixture
def cache(_env) -> FakeCache:
	return _env


def _graph(recovery="resume", idem="K-1", write_tool=WRITE_TOOL, with_idem=True):
	inp = {"title": "x"}
	if with_idem:
		inp["idempotency_key"] = idem
	return {
		"schema_version": "1.0.0",
		"profile": "procedure",
		"entry": "w",
		"contract": {
			"input_schema": {},
			"output_schema": {},
			"applies_when": [],
			"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
			"limits": {"max_nodes": 50, "max_writes": 10, "max_external_calls": 20, "fail_closed": True},
		},
		"nodes": [
			{
				"id": "w",
				"type": "tool.call",
				"config": {"tool_id": write_tool, "recovery": recovery, "input": inp},
				"next": "out",
			},
			{"id": "out", "type": "output", "config": {"value": {"$from": "w"}}},
		],
	}


class Invoker:
	def __init__(self, fail_times=0):
		self.calls = []
		self.fail_times = fail_times

	def __call__(self, tool_id, args):
		self.calls.append((tool_id, dict(args)))
		if len(self.calls) <= self.fail_times:
			return ToolInvocation(tool_id=tool_id, args=args, success=False, result=None, error="flaky")
		return ToolInvocation(tool_id=tool_id, args=args, success=True, result={"name": "TODO-1"}, error=None)


def _classify(tool_id):
	ptype = "create" if tool_id == WRITE_TOOL else "read"
	return types.SimpleNamespace(ptype=ptype, doctype="ToDo", recovery_guarantee=None)


def _run(graph, invoker, **kw):
	return execute_procedure(
		PinnedVersion(graph=graph, fingerprint="fp"),
		{},
		tool_invoker=invoker,
		run_id="R",
		classify_tool=_classify,
		procedure_name="proc",
		**kw,
	)


# -- key derivation / reservation ---------------------------------------------------------


def test_key_changes_with_version_and_inputs():
	base = dict(procedure_name="p", procedure_version="v1", normalised_inputs={"a": 1}, target_identity="t")
	k = idempotency.derive_idempotency_key(**base)
	assert k != idempotency.derive_idempotency_key(**{**base, "procedure_version": "v2"})
	assert k != idempotency.derive_idempotency_key(**{**base, "normalised_inputs": {"a": 2}})
	assert k != idempotency.derive_idempotency_key(**{**base, "procedure_name": "q"})


def test_key_normalises_sets_and_nesting():
	a = idempotency.derive_idempotency_key(
		procedure_name="p", procedure_version="v", normalised_inputs={"s": {3, 1, 2}, "n": {"b": 1, "a": 2}}, target_identity="t"
	)
	b = idempotency.derive_idempotency_key(
		procedure_name="p", procedure_version="v", normalised_inputs={"n": {"a": 2, "b": 1}, "s": {1, 2, 3}}, target_identity="t"
	)
	assert a == b


def test_reservation_expires_with_window(cache):
	assert idempotency.reserve_idempotency_key("k", window_seconds=10)
	assert not idempotency.reserve_idempotency_key("k", window_seconds=10)
	cache.clock.advance(11)
	assert idempotency.reserve_idempotency_key("k", window_seconds=10)


def test_release_swallows_cache_errors(monkeypatch, cache):
	def boom(_k):
		raise OSError("down")

	monkeypatch.setattr(cache, "delete", boom)
	idempotency.release_idempotency_key("k")


# -- runtime write path --------------------------------------------------------------------


def test_write_without_idempotency_key_never_invokes():
	inv = Invoker()
	out = _run(_graph(with_idem=False), inv)
	assert out.status == ProcedureOutcome.FAILED and inv.calls == []


def test_write_without_recovery_mode_never_invokes():
	inv = Invoker()
	out = _run(_graph(recovery="bogus"), inv)
	assert out.status == ProcedureOutcome.FAILED and inv.calls == []


def test_second_run_with_held_reservation_is_noop_duplicate(cache):
	inv = Invoker()
	assert idempotency.reserve_idempotency_key("K-1")  # a concurrent attempt holds it
	out = _run(_graph(), inv)
	assert out.status == ProcedureOutcome.SUCCESS
	assert inv.calls == []
	assert any(i.get("duplicate") for i in out.tool_invocations)


def test_reservation_released_after_successful_write(cache):
	inv = Invoker()
	_run(_graph(), inv)
	assert len(inv.calls) == 1
	assert idempotency.reserve_idempotency_key("K-1")  # released: key is free again


def test_retry_mode_retries_once_when_guard_disabled(cache):
	inv = Invoker(fail_times=1)
	out = _run(_graph(recovery="retry"), inv)
	assert out.status == ProcedureOutcome.SUCCESS and len(inv.calls) == 2


def test_guard_rejection_blocks_retry_and_keeps_reservation(cache):
	inv = Invoker(fail_times=5)
	out = _run(_graph(recovery="retry"), inv, replay_guard_enabled=True)
	assert out.status == ProcedureOutcome.FAILED
	assert len(inv.calls) == 1  # declared guarantee "none" -> no second invocation
	assert not idempotency.reserve_idempotency_key("K-1")  # still reserved after rejection
	assert any(i.get("guard_rejected") for i in out.tool_invocations)


def test_failed_write_without_retry_releases_reservation(cache):
	inv = Invoker(fail_times=1)
	out = _run(_graph(recovery="resume"), inv)
	assert out.status == ProcedureOutcome.FAILED and len(inv.calls) == 1
	assert idempotency.reserve_idempotency_key("K-1")


def test_tool_raising_fails_node_not_process(cache):
	def boom(tool_id, args):
		raise RuntimeError("kaboom")

	out = _run(_graph(), boom)
	assert out.status == ProcedureOutcome.FAILED and "kaboom" in (out.error or "")


# -- ReplayGuard decision table (bearing on duplicate writes) -------------------------------


@pytest.mark.parametrize("level", ["none", "status_resolvable", "fenceable"])
def test_guard_rejects_unresolved_retry(level):
	d = ReplayGuard().check(operation_key="o", tool_guarantee=level, recovery_session=RecoverySession())
	assert not d.allowed and d.still_reserved


def test_guard_bare_read_never_unlocks():
	s = RecoverySession()
	s.record_read("o")
	assert not ReplayGuard().check(operation_key="o", tool_guarantee="none", recovery_session=s).allowed


def test_guard_unknown_status_does_not_unlock_and_failed_fence_does_not_either():
	s = RecoverySession()
	s.record_status_check("o", "UNKNOWN")
	s.record_fence("o", fenced=False)
	g = ReplayGuard()
	assert not g.check(operation_key="o", tool_guarantee="status_resolvable", recovery_session=s).allowed
	assert not g.check(operation_key="o", tool_guarantee="fenceable", recovery_session=s).allowed


def test_guard_resolution_is_per_operation_key():
	s = RecoverySession()
	s.record_status_check("other", "NOT_COMMITTED")
	assert not ReplayGuard().check(operation_key="o", tool_guarantee="status_resolvable", recovery_session=s).allowed


def test_guard_committed_blocks_all_but_server_idempotent():
	s = RecoverySession()
	s.record_status_check("o", "COMMITTED")
	g = ReplayGuard()
	for lvl in ("none", "status_resolvable", "fenceable"):
		assert not g.check(operation_key="o", tool_guarantee=lvl, recovery_session=s).allowed
	assert g.check(operation_key="o", tool_guarantee="server_idempotent", recovery_session=s).allowed
