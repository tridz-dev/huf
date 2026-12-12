"""ops.flow_adapter: policy-mode failure routing and state-leak guards."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
import pytest

from huf.ai.decision import service
from huf.ai.decision.ops import flow_adapter as fa
from huf.ai.decision.types import DecisionResponse, DecisionStatus, ServiceResult
from huf.ai.flow.nodes.routing import router_policy

from ._builders import success

EDGES = [{"to": "a", "label": "A"}, {"to": "b", "label": "B"}]


@pytest.fixture
def router():
	run = SimpleNamespace(name="FR-1", context_json=None, db_set=Mock())
	with patch.object(fa, "_current_published_version", return_value="p-v1"), patch.object(fa, "commit_if_background"):
		yield fa.make_flow_decision_router(run, None), run


def call(r, config=None, edges=EDGES, ctx=None):
	return r(SimpleNamespace(name="FR-1"), {"id": "n1"}, {"policy": "p"} if config is None else config, {} if ctx is None else ctx, edges)


def test_factory_requires_flow_run():
	with pytest.raises(ValueError):
		fa.make_flow_decision_router(None, None)


@pytest.mark.parametrize("config", [{}, {"policy": ""}, {"policy": 5}, {"policy": None}])
def test_missing_or_non_string_policy_fails_without_service_call(router, config):
	with patch.object(service, "run_policy") as rp:
		assert call(router[0], config).error_code == "decision_router_no_policy"
	rp.assert_not_called()


@pytest.mark.parametrize("edges", [[], None, [{}], [{"to": ""}], ["a"]])
def test_no_usable_candidates_fails(router, edges):
	with patch.object(service, "run_policy") as rp:
		assert call(router[0], edges=edges).error_code == "decision_router_no_candidates"
	rp.assert_not_called()


def test_duplicate_edges_collapse_to_unique_options(router):
	seen = {}
	with patch.object(service, "run_policy", side_effect=lambda *a, **k: seen.update(k) or ServiceResult(status=service.DISABLED)):
		call(router[0], edges=EDGES + EDGES)
	assert seen["candidates"] == ()  # answers are the policy's options, never edge ids


def test_service_disabled_and_shadow_and_no_response_are_failed(router):
	for result, code in (
		(ServiceResult(status=service.DISABLED), "decision_runtime_disabled"),
		(ServiceResult(status=service.SHADOW_ENQUEUED), "decision_router_shadow_mode"),
		(ServiceResult(status=DecisionStatus.SUCCESS, response=None), "decision_router_no_response"),
	):
		with patch.object(service, "run_policy", return_value=result):
			resp = call(router[0])
		assert (resp.status, resp.error_code) == (DecisionStatus.FAILED, code)


def test_success_response_passes_through(router):
	ok = success("a")
	with patch.object(service, "run_policy", return_value=ServiceResult(status=DecisionStatus.SUCCESS, response=ok)):
		assert call(router[0]) is ok


@pytest.mark.parametrize("exc", [ValueError("no published version"), frappe.ValidationError("bad")])
def test_expected_service_errors_become_failed_response(router, exc):
	with patch.object(service, "run_policy", side_effect=exc):
		assert call(router[0]).status == DecisionStatus.FAILED


@pytest.mark.xfail(strict=True, reason="BUG R2#F7: raw exception text is copied into response.error_code / flow reason")
def test_error_code_is_a_fixed_code_not_exception_text(router):
	with patch.object(service, "run_policy", side_effect=ValueError("secret table detail")):
		assert "secret" not in (call(router[0]).error_code or "")


@pytest.mark.xfail(strict=True, reason="BUG R2#F7: non-ValueError exceptions escape the adapter instead of routing uncertain")
def test_unexpected_exception_routes_to_failed_response(router):
	with patch.object(service, "run_policy", side_effect=RuntimeError("db gone")):
		assert call(router[0]).status == DecisionStatus.FAILED


@pytest.mark.xfail(strict=True, reason="BUG R2#F7: RuntimeError in adapter escapes exec_policy_route; must go to uncertain_next")
def test_policy_route_converts_unexpected_exception_to_uncertain(router):
	with patch.object(router_policy, "runtime_enabled", return_value=True), patch.object(service, "run_policy", side_effect=RuntimeError("boom")):
		out = router_policy.exec_policy_route(SimpleNamespace(name="FR-1"), {"id": "n"}, {"policy": "p"}, {}, [{"node_id": "a", "label": "A"}, {"node_id": "b", "label": "B"}], "review", None, {})
	assert out["next_node_id"] == "review"


def test_state_never_contains_pin_key_and_does_not_alias_context():
	ctx = {"a": 1, fa.PIN_CONTEXT_KEY: {"n": {}}, "nested": {"x": 1}}
	state = fa._build_state({}, ctx)
	assert fa.PIN_CONTEXT_KEY not in state and state is not ctx
	bound = fa._build_state({"state_bindings": [{"name": "all", "path": "$"}]}, ctx)
	assert fa.PIN_CONTEXT_KEY not in bound["all"] and bound["all"] is not ctx


def test_state_bindings_skip_malformed_entries_and_mirror_paths():
	cfg = {"state_bindings": ["x", {"name": "s"}, {"path": "t.subject"}, {"name": "subject", "path": "t.subject"}]}
	state = fa._build_state(cfg, {"t": {"subject": "hi"}})
	assert state["subject"] == "hi" and state["t"]["subject"] == "hi" and len(state) == 2


def test_pin_reused_per_node_and_repinned_when_policy_changes():
	run = SimpleNamespace(name="FR-1", context_json=None, db_set=Mock())
	ctx: dict = {}
	with patch.object(fa, "_current_published_version", side_effect=["v1", "v2", "v9"]) as cur, patch.object(fa, "commit_if_background"):
		assert fa._pinned_version(run, ctx, "n", "p") == "v1"
		assert fa._pinned_version(run, ctx, "n", "p") == "v1"  # pinned: published moved on
		assert fa._pinned_version(run, ctx, "n", "other") == "v2"  # different policy re-pins
	assert cur.call_count == 2


def test_unpublished_policy_pins_nothing():
	with patch.object(fa, "_current_published_version", return_value=None):
		ctx: dict = {}
		assert fa._pinned_version(SimpleNamespace(name="x"), ctx, "n", "p") is None and fa.PIN_CONTEXT_KEY not in ctx
