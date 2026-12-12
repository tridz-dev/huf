"""Desk run_decision argument handling, JSON safety and idempotent replay (no site, patched seams)."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import frappe
import pytest

from huf.ai.decision.api import common, read as read_api, run
from huf.ai.decision.types import DecisionIdentity, DecisionResponse, DecisionStatus, ServiceResult

from ._builders import answer


@pytest.fixture
def desk(monkeypatch):
	"""Desk caller with every DB/permission seam stubbed; records the http status code."""
	local = SimpleNamespace(response={}, session=SimpleNamespace(user="u@example.com"))
	monkeypatch.setattr(frappe, "local", local, raising=False)
	monkeypatch.setattr(frappe, "session", local.session, raising=False)

	def _throw(msg, exc=frappe.ValidationError, *a, **k):
		raise exc(msg)

	monkeypatch.setattr(frappe, "throw", _throw)
	monkeypatch.setattr(run, "require_capability", lambda cap: None)
	monkeypatch.setattr(run, "find_replay", lambda *a, **k: None)
	monkeypatch.setattr(run, "_is_external_api_caller", lambda *_: False)
	monkeypatch.setattr(run, "_is_admin", lambda *a: False)
	return local


def test_json_arg_decoding_contract():
	assert common._json_arg(None) is None and common._json_arg("  ") is None
	assert common._json_arg('{"a": 1}') == {"a": 1} and common._json_arg([1]) == [1]
	with pytest.raises(ValueError):
		common._json_arg("{")


def test_bad_origin_type_rejected(desk):
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", origin_type="Flow")


def test_both_or_neither_policy_and_definition_is_400(desk):
	for kw in ({}, {"policy": "p", "definition": {"questions": []}}):
		desk.response.clear()
		with pytest.raises(frappe.ValidationError):
			run.run_decision(**kw)
		assert desk.response["http_status_code"] == 400


def test_ad_hoc_definition_without_model_is_400(desk):
	with pytest.raises(frappe.ValidationError):
		run.run_decision(definition={"policy_id": "x"})
	assert desk.response["http_status_code"] == 400


def test_candidates_must_be_list_and_well_formed(desk):
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", candidates='{"id": "a"}')
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", candidates=[{"description": "no id"}])
	assert desk.response["http_status_code"] == 400


def test_invalid_state_json_is_400_not_500(desk):
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", state="{not json")
	assert desk.response["http_status_code"] == 400


def test_invalid_candidates_json_is_400(desk):
	with pytest.raises(frappe.ValidationError):
		run.run_decision(policy="p", candidates="[{")


def test_invalid_definition_json_is_400(desk):
	with pytest.raises(frappe.ValidationError):
		run.run_decision(definition="{", decision_model="m")


def test_replay_short_circuits_before_service(desk, monkeypatch):
	stored = {"status": "success", "decision_call": "DC-1", "response": None, "idempotent_replay": True}
	monkeypatch.setattr(run, "find_replay", lambda owner, key, api_key=None: stored)
	with patch.object(run.service, "run_policy") as rp:
		assert run.run_decision(policy="p", idempotency_key="k") is stored
	rp.assert_not_called()


def test_find_replay_without_key_never_queries(monkeypatch):
	calls = []
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: calls.append(a)), raising=False)
	assert run.find_replay("u", None) is None and run.find_replay("u", "") is None
	assert calls == []


def test_find_replay_scopes_by_owner_and_credential(monkeypatch):
	seen = {}
	row = SimpleNamespace(name="DC-1", status="success")
	db = SimpleNamespace(get_value=lambda dt, filters, fields, as_dict=False: seen.update(filters) or row)
	monkeypatch.setattr(frappe, "db", db, raising=False)
	out = run.find_replay("u", "k")
	assert out["idempotent_replay"] is True and out["decision_call"] == "DC-1"
	assert seen == {"idempotency_key": "k", "owner": "u", "api_key": ["is", "not set"]}
	run.find_replay("u", "k", "KEY1")
	assert seen["api_key"] == "KEY1"


def test_find_replay_miss_returns_none(monkeypatch):
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: None), raising=False)
	assert run.find_replay("u", "k") is None


def test_rebuild_response_tolerates_corrupt_stored_json(monkeypatch):
	row = SimpleNamespace(
		name="DC-1", status="success", answer_json="{broken", deployment_fallback_chain="[oops", origin_ref=None,
		latency_ms=None, deployment_fallback_count=None, fallback_action=None, backend_adapter=None, resolved_model=None,
		resolved_model_version=None, requested_model=None, resolved_provider=None, resolved_deployment=None,
		resolved_provider_model_id=None, input_tokens=None, output_tokens=None, cost=None, cost_source=None,
		error_code=None, gate_result=None, deployment_selection_source=None, decision_model=None,
	)
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: row), raising=False)
	out = run.rebuild_response("DC-1")
	assert out["response"]["answers"] == {} and out["response"]["deployment_fallback_chain"] == []


def test_rebuild_response_missing_call_raises_not_found(monkeypatch):
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: None), raising=False)
	with pytest.raises(frappe.DoesNotExistError):
		run.rebuild_response("nope")


def _result_with_metadata(meta):
	a = answer("billing")
	a = replace(a, backend_metadata=meta)
	resp = DecisionResponse(status=DecisionStatus.SUCCESS, identity=DecisionIdentity(canonical_model="m"), answers={"route": a})
	return ServiceResult(status=DecisionStatus.SUCCESS, response=resp, decision_call="DC-1")


def test_serialized_result_hides_raw_metadata_without_admin():
	out = run._serialize_service_result(_result_with_metadata({"raw": "x"}), include_raw=False)
	assert "backend_metadata" not in out["response"]["answers"]["route"]


def test_rest_jsonable_sanitises_nan_and_decimal():
	import datetime
	import decimal

	data = read_api.jsonable({"c": float("nan"), "i": float("inf"), "d": decimal.Decimal("1.5"), "t": datetime.timedelta(seconds=2), "b": b"ok"})
	assert json.loads(json.dumps(data, allow_nan=False)) == {"c": None, "i": None, "d": 1.5, "t": 2.0, "b": "ok"}


def test_desk_serialization_is_strict_json_safe():
	out = run._serialize_service_result(_result_with_metadata({"score": float("nan")}), include_raw=True)
	json.dumps(out, allow_nan=False)


def test_foreign_agent_run_is_rejected_before_the_policy_runs(desk, monkeypatch):
	seen = {}
	monkeypatch.setattr(run.service, "run_policy", lambda **k: seen.update(k) or ServiceResult(status=service_disabled()))
	monkeypatch.setattr(run, "stamp_call", lambda *a, **k: None)
	monkeypatch.setattr(common, "has_capability", lambda *a: False)
	monkeypatch.setattr(frappe, "_", lambda m, *a, **k: m, raising=False)
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: "victim@example.com", exists=lambda *a, **k: True), raising=False)
	with pytest.raises(frappe.PermissionError):
		run.run_decision(policy="p", agent_run="AR-OF-ANOTHER-USER")
	assert seen == {} and desk.response["http_status_code"] == 403


@pytest.fixture
def owners(monkeypatch):
	"""check_agent_run_owner with a stubbed run owner and capability set."""
	state = SimpleNamespace(caps={"x"}, owner="victim@example.com")
	monkeypatch.setattr(frappe, "local", SimpleNamespace(response={}), raising=False)
	monkeypatch.setattr(frappe, "session", SimpleNamespace(user="u@example.com"), raising=False)
	monkeypatch.setattr(frappe, "_", lambda m, *a, **k: m, raising=False)
	monkeypatch.setattr(frappe, "throw", lambda msg, exc=frappe.ValidationError, *a, **k: (_ for _ in ()).throw(exc(msg)))
	monkeypatch.setattr(frappe, "db", SimpleNamespace(get_value=lambda *a, **k: state.owner), raising=False)
	monkeypatch.setattr(common, "has_capability", lambda user, cap: cap in state.caps)
	return state


def test_owner_may_attach_own_run(owners):
	owners.owner = "u@example.com"
	common.check_agent_run_owner("AR-1")


def test_foreign_run_is_refused_with_403(owners):
	with pytest.raises(frappe.PermissionError):
		common.check_agent_run_owner("AR-1")
	assert frappe.local.response["http_status_code"] == 403


def test_admin_may_attach_any_run(owners):
	owners.caps = {"decision.admin"}
	common.check_agent_run_owner("AR-1")


def test_admin_may_attach_system_run(owners):
	owners.caps, owners.owner = {"decision.admin"}, "Administrator"
	common.check_agent_run_owner("AR-1")


def test_no_reference_is_a_noop(owners):
	common.check_agent_run_owner(None)


def service_disabled():
	return run.service.DISABLED
