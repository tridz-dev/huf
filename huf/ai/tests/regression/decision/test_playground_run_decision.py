"""Playground run_decision: origin handling, replay body mismatch (F8) and latency cap (F8).

Replay body mismatch is a 409-style validation error; latency budgets are capped at 300000 ms.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import frappe
import pytest

from huf.ai.decision.api import run
from huf.ai.decision.types import ServiceResult

from ._builders import success

MAX_REASONABLE_BUDGET_MS = 300_000
REAL_FIND_REPLAY = run.find_replay


@pytest.fixture
def pg(monkeypatch):
	"""Playground caller (session, not external) with permission and DB seams stubbed."""
	local = SimpleNamespace(response={}, session=SimpleNamespace(user="u@example.com"))
	monkeypatch.setattr(frappe, "local", local, raising=False)
	monkeypatch.setattr(frappe, "session", local.session, raising=False)
	monkeypatch.setattr(frappe, "_", lambda m, *a, **k: m, raising=False)

	def _throw(msg, exc=frappe.ValidationError, *a, **k):
		raise exc(msg)

	monkeypatch.setattr(frappe, "throw", _throw)
	monkeypatch.setattr(run, "require_capability", lambda cap: None)
	monkeypatch.setattr(run, "check_agent_run_owner", lambda *a, **k: None)
	monkeypatch.setattr(run, "stamp_call", lambda *a, **k: None)
	monkeypatch.setattr(run, "_is_external_api_caller", lambda *_: False)
	monkeypatch.setattr(run, "_is_admin", lambda *a: False)
	monkeypatch.setattr(run, "find_replay", lambda *a, **k: None)
	return local


def _service_ok(**kw):
	return ServiceResult(status=success().status, response=success(), decision_call="DC-NEW", **kw)


def _recording_service(monkeypatch):
	calls = []

	def _run_policy(**kwargs):
		calls.append(kwargs)
		return _service_ok()

	monkeypatch.setattr(run.service, "run_policy", _run_policy)
	return calls


def test_playground_origin_is_default_and_forwarded(pg, monkeypatch):
	calls = _recording_service(monkeypatch)
	run.run_decision(policy="p")
	assert calls[0]["origin"].origin_type == "Playground"
	assert calls[0]["surface"] == "Playground" and calls[0]["mode"] == "Manual"


@pytest.mark.parametrize("bad", ["Desk", "desk", "", "Flow", "playground"])
def test_non_playground_non_api_origin_rejected_without_running(pg, monkeypatch, bad):
	calls = _recording_service(monkeypatch)
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", origin_type=bad)
	assert calls == []


def test_playground_origin_is_not_rate_limited_or_kill_switched(pg, monkeypatch):
	calls = _recording_service(monkeypatch)
	monkeypatch.setattr(run, "_enforce_external_rate_limit", lambda: (_ for _ in ()).throw(AssertionError("rate limited")))
	monkeypatch.setattr(run.service, "is_runtime_enabled", lambda: (_ for _ in ()).throw(AssertionError("kill switch checked")))
	for _ in range(100):
		run.run_decision(policy="p")
	assert len(calls) == 100


def test_external_caller_origin_is_forced_to_api_and_counted(pg, monkeypatch):
	monkeypatch.setattr(run, "_is_external_api_caller", lambda *_: True)
	monkeypatch.setattr(run, "_check_external_api_access", lambda *a, **k: None)
	monkeypatch.setattr(run.service, "is_runtime_enabled", lambda: True)
	limited = []
	monkeypatch.setattr(run, "_enforce_external_rate_limit", lambda: limited.append(1))
	calls = _recording_service(monkeypatch)
	run.run_decision(policy="p", origin_type="Playground")
	assert calls[0]["origin"].origin_type == "API" and limited == [1]


def test_kill_switch_refuses_external_with_503_before_rate_limit(pg, monkeypatch):
	monkeypatch.setattr(run, "_is_external_api_caller", lambda *_: True)
	monkeypatch.setattr(run.service, "is_runtime_enabled", lambda: False)
	limited = []
	monkeypatch.setattr(run, "_enforce_external_rate_limit", lambda: limited.append(1))
	calls = _recording_service(monkeypatch)
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p")
	assert pg.response["http_status_code"] == 503 and limited == [] and calls == []


def test_replay_short_circuits_even_when_kill_switch_is_off(pg, monkeypatch):
	"""Current contract: a stored replay is served before the kill switch is consulted."""
	stored = {"status": "success", "decision_call": "DC-1", "response": None, "idempotent_replay": True}
	monkeypatch.setattr(run, "find_replay", lambda *a, **k: stored)
	monkeypatch.setattr(run, "_is_external_api_caller", lambda *_: True)
	monkeypatch.setattr(run.service, "is_runtime_enabled", lambda: False)
	calls = _recording_service(monkeypatch)
	assert run.run_decision(policy="p", idempotency_key="k") is stored
	assert calls == []


def test_same_key_same_body_replays_without_running(pg, monkeypatch):
	row = SimpleNamespace(name="DC-1", status="success")
	monkeypatch.setattr(run, "find_replay", REAL_FIND_REPLAY)
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: row), raising=False)
	calls = _recording_service(monkeypatch)
	out = run.run_decision(policy="p", state='{"a": 1}', idempotency_key="k")
	assert out["idempotent_replay"] is True and calls == []


def test_f8_replay_with_different_state_is_not_served_stale(pg, monkeypatch):
	row = SimpleNamespace(name="DC-1", status="success", request_hash=run.request_fingerprint(policy="p", state={"a": 1}))
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: row), raising=False)
	monkeypatch.setattr(run, "find_replay", REAL_FIND_REPLAY)
	calls = _recording_service(monkeypatch)
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", state='{"a": 2}', idempotency_key="k")
	assert pg.response["http_status_code"] == 409 and calls == []


def test_f8_replay_with_different_policy_is_not_served_stale(pg, monkeypatch):
	row = SimpleNamespace(name="DC-1", status="success", request_hash=run.request_fingerprint(policy="p"))
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: row), raising=False)
	monkeypatch.setattr(run, "find_replay", REAL_FIND_REPLAY)
	calls = _recording_service(monkeypatch)
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="other-policy", idempotency_key="k")
	assert calls == []


def test_replay_with_equivalent_json_state_text_still_replays(pg, monkeypatch):
	row = SimpleNamespace(name="DC-1", status="success", request_hash=run.request_fingerprint(policy="p", state={"a": 1}))
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: row), raising=False)
	monkeypatch.setattr(run, "find_replay", REAL_FIND_REPLAY)
	out = run.run_decision(policy="p", state='{ "a" : 1 }', idempotency_key="k")
	assert out["idempotent_replay"] is True and "request_hash" not in out


def test_latency_budget_is_forwarded_as_int(pg, monkeypatch):
	calls = _recording_service(monkeypatch)
	run.run_decision(policy="p", latency_budget_ms="2500")
	assert calls[0]["latency_budget_ms"] == 2500


def test_missing_or_zero_latency_budget_uses_surface_default(pg, monkeypatch):
	calls = _recording_service(monkeypatch)
	run.run_decision(policy="p")
	run.run_decision(policy="p", latency_budget_ms=0)
	assert [c["latency_budget_ms"] for c in calls] == [None, None]


def test_non_numeric_latency_budget_is_a_400_validation_error(pg, monkeypatch):
	_recording_service(monkeypatch)
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", latency_budget_ms="soon")
	assert pg.response["http_status_code"] == 400


def test_f8_huge_latency_budget_is_capped(pg, monkeypatch):
	calls = _recording_service(monkeypatch)
	run.run_decision(policy="p", latency_budget_ms=10**9)
	assert calls[0]["latency_budget_ms"] <= MAX_REASONABLE_BUDGET_MS


def test_f8_negative_latency_budget_rejected_at_api(pg, monkeypatch):
	calls = _recording_service(monkeypatch)
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", latency_budget_ms=-5)
	assert calls == []


def test_replay_of_call_stored_before_the_upgrade_without_a_hash_still_replays(pg, monkeypatch):
	row = SimpleNamespace(name="DC-1", status="success", request_hash=None)
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: row), raising=False)
	monkeypatch.setattr(run, "find_replay", REAL_FIND_REPLAY)
	calls = _recording_service(monkeypatch)
	out = run.run_decision(policy="p", state='{"anything": 1}', idempotency_key="k")
	assert out["idempotent_replay"] is True and calls == []
