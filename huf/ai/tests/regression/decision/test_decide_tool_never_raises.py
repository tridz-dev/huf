"""decide tool: run_decide must never raise and must return a model-safe dict."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from huf.ai.decision import decide_tool, service
from huf.ai.decision.decide_tool import _PolicyShape, run_decide
from huf.ai.decision.decide_tool.tool import _parse_candidates, tool_slug
from huf.ai.decision.types import DecisionOrigin, DecisionStatus, ServiceResult

from ._builders import success

ORIGIN = DecisionOrigin(origin_type="Agent Run", agent="AGT-1", agent_run="AR-1")
FIXED = _PolicyShape(False, 0)
PICK = _PolicyShape(True, 0)


def agent(mode="Enforce", policy="triage"):
	row = SimpleNamespace(surface="Agent Tool", policy=policy, mode=mode, enabled=True, priority=100, latency_budget_ms=None)
	return SimpleNamespace(name="AGT-1", decision_bindings=[row])


@pytest.fixture(autouse=True)
def _quiet_trace():
	with patch.object(decide_tool, "_finish_trace", return_value={"t": 1}), patch.object(decide_tool.frappe, "logger", create=True):
		yield


def decide(shape=FIXED, **kw):
	kw.setdefault("candidates", None)
	with patch.object(decide_tool, "_policy_shape", return_value=shape):
		return run_decide(agent(), policy="triage", state="x", origin=ORIGIN, **kw)


@pytest.mark.parametrize("bad", ["x", {"id": "a"}, [1], [None], [{"id": ""}], [{"id": 3}], [{"description": "d"}], [["a"]]])
def test_malformed_candidates_return_error_dict(bad):
	with patch.object(service, "run_policy") as rp:
		out = decide(PICK, candidates=bad)
	rp.assert_not_called()
	assert out["status"] == "error" and out["answer"] is None


@pytest.mark.xfail(strict=True, reason="BUG R2#F5: non-iterable candidates (int) raise TypeError out of run_decide")
def test_non_iterable_candidates_do_not_raise():
	assert decide(PICK, candidates=5)["status"] == "error"


@pytest.mark.parametrize("exc_name", ["ValueError", "RuntimeError", "DoesNotExistError", "ValidationError"])
@pytest.mark.xfail(strict=True, reason="BUG R2#F5: service.run_policy exceptions propagate although run_decide 'never raises'")
def test_service_exception_returns_error_dict(exc_name):
	import frappe

	exc = {"ValueError": ValueError, "RuntimeError": RuntimeError, "DoesNotExistError": frappe.DoesNotExistError, "ValidationError": frappe.ValidationError}[exc_name]
	with patch.object(service, "run_policy", side_effect=exc("policy gone")):
		out = decide()
	assert out["status"] in ("error", "unavailable")


def test_policy_shape_failure_does_not_leak_detail():
	with patch.object(decide_tool, "_policy_shape", side_effect=RuntimeError("secret table")):
		out = run_decide(agent(), policy="triage", state="x", candidates=None, origin=ORIGIN)
	assert out["status"] == "error" and "secret" not in json.dumps(out)


@pytest.mark.parametrize("status", [s for s in DecisionStatus if s != DecisionStatus.SUCCESS])
def test_every_failed_status_is_unavailable(status):
	from huf.ai.decision.types import DecisionResponse

	result = ServiceResult(status=status, response=DecisionResponse(status=status, error_code="E"))
	with patch.object(service, "run_policy", return_value=result):
		out = decide()
	assert out["status"] == "unavailable" and out["answer"] is None


def test_none_response_is_unavailable():
	with patch.object(service, "run_policy", return_value=ServiceResult(status=service.DISABLED, response=None)):
		assert decide()["status"] == "unavailable"


def test_multi_question_answers_returned_as_mapping_without_confidence():
	resp = success("a")
	resp.answers["second"] = resp.answers["route"]
	with patch.object(service, "run_policy", return_value=ServiceResult(status=DecisionStatus.SUCCESS, response=resp)):
		out = decide()
	assert set(out["answer"]) == {"route", "second"} and out["confidence"] is None


def test_shadow_binding_never_reveals_answer():
	with patch.object(decide_tool, "_policy_shape", return_value=FIXED), patch.object(
		service, "run_policy", return_value=ServiceResult(status=service.SHADOW_ENQUEUED)
	):
		out = run_decide(agent("Shadow"), policy="triage", state="x", candidates=None, origin=ORIGIN)
	assert out["status"] == "shadow" and out["answer"] is None


def test_candidates_truncated_to_policy_cap_and_tagged_model_supplied():
	seen = {}
	cands = [{"id": f"c{i}"} for i in range(5)]
	with patch.object(service, "run_policy", side_effect=lambda **k: seen.update(k) or ServiceResult(status=service.DISABLED)):
		decide(_PolicyShape(True, 2), candidates=cands)
	assert [o.id for o in seen["candidates"]] == ["c0", "c1"] and seen["candidate_resolver_id"] == "decide_tool"


def test_parse_candidates_contract():
	assert _parse_candidates(None) == (None, None) and _parse_candidates("") == (None, None)
	assert _parse_candidates('[{"id":"a"}]')[0] == [{"id": "a"}]
	parsed, err = _parse_candidates("[{")
	assert parsed is None and json.loads(err)["status"] == "error"


def test_tool_slug_is_safe_and_stable():
	assert tool_slug("Triage / Billing!") == "decide_triage_billing" and tool_slug("!!!") == "decide_policy"
