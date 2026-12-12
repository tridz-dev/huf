"""router.decision node: backend mode vs policy mode gating and failure routing."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from huf.ai.decision.backends.fake import FakeDecisionBackend
from huf.ai.decision.types import DecisionStatus
from huf.ai.flow.nodes.routing import router_decision as rd
from huf.ai.flow.nodes.routing import router_policy

from ._builders import RawBackend, answer

_REAL_AI_BLOCKED = rd._ai_blocked
CANDS = [{"node_id": "billing", "label": "Billing"}, {"node_id": "shipping", "label": "Shipping"}]


def cfg(**over):
	base = {"candidates": CANDS, "uncertain_next": "review", "state": {"m": "hi"}}
	base.update(over)
	return base


@pytest.fixture(autouse=True)
def _ai_on():
	with patch.object(rd, "_ai_blocked", return_value=None):
		yield


def decision_of(result):
	return result["output"]["decision"], result["output"]["reason"], result["next_node_id"]


def test_happy_path_routes_first_option():
	backend = FakeDecisionBackend(answers={"route": answer("shipping")})
	assert decision_of(rd.exec_decision_route(cfg(), backend=backend)) == ("success", "decision_selected", "shipping")


def test_missing_uncertain_next_fails_fast_without_calling_backend():
	backend = FakeDecisionBackend()
	out = rd.exec_decision_route(cfg(uncertain_next=""), backend=backend)
	assert out["status"] == "failed" and backend.call_count == 0


@pytest.mark.parametrize("candidates", [None, [], CANDS[:1], [CANDS[0], CANDS[0]], ["x", 5, {"node_id": ""}]])
def test_fewer_than_two_distinct_candidates_fails_fast(candidates):
	backend = FakeDecisionBackend()
	out = rd.exec_decision_route(cfg(candidates=candidates), backend=backend)
	assert out["status"] == "failed" and backend.call_count == 0


def test_unregistered_backend_name_routes_uncertain():
	out = rd.exec_decision_route(cfg(backend="does-not-exist"))
	assert decision_of(out)[0] == "uncertain" and out["next_node_id"] == "review"


@pytest.mark.parametrize("status", [DecisionStatus.TIMEOUT, DecisionStatus.UNAVAILABLE, DecisionStatus.RATE_LIMITED, DecisionStatus.AUTHENTICATION_FAILED])
def test_provider_error_statuses_route_uncertain_with_stable_code(status):
	out = rd.exec_decision_route(cfg(), backend=FakeDecisionBackend(status=status))
	decision, reason, nxt = decision_of(out)
	assert (decision, nxt) == ("uncertain", "review") and reason.startswith("DECISION_")


def test_backend_exception_is_swallowed_and_secret_not_leaked():
	out = rd.exec_decision_route(cfg(), backend=RawBackend(exc=RuntimeError("sk-SECRET-key leaked")))
	assert "sk-SECRET" not in repr(out) and out["next_node_id"] == "review"


def test_backend_picks_non_candidate_goes_uncertain():
	out = rd.exec_decision_route(cfg(), backend=FakeDecisionBackend(answers={"route": answer("refunds")}))
	assert out["next_node_id"] == "review"


def test_abstain_none_answer_does_not_pick_a_branch():
	out = rd.exec_decision_route(cfg(), backend=FakeDecisionBackend(answers={"route": answer("none")}))
	assert out["next_node_id"] == "review"


def test_low_confidence_gate_from_config_string():
	backend = FakeDecisionBackend(answers={"route": answer("billing", 0.3)})
	out = rd.exec_decision_route(cfg(minimum_confidence="0.8"), backend=backend)
	assert decision_of(out) == ("uncertain", "decision_low_confidence", "review")


def test_garbage_threshold_is_ignored_not_fatal():
	backend = FakeDecisionBackend(answers={"route": answer("billing", 0.1)})
	assert rd.exec_decision_route(cfg(minimum_confidence="abc"), backend=backend)["next_node_id"] == "billing"


@pytest.mark.parametrize("reason", ["ai_disabled", "budget_exceeded"])
def test_ai_block_never_reaches_backend(reason):
	backend = FakeDecisionBackend()
	with patch.object(rd, "_ai_blocked", return_value=reason):
		out = rd.exec_decision_route(cfg(), backend=backend)
	assert backend.call_count == 0 and decision_of(out) == ("uncertain", reason, "review")


def test_kill_switch_read_error_fails_closed():
	from huf.ai import run_budget

	with patch.object(run_budget, "assert_ai_enabled", side_effect=RuntimeError("db down")):
		assert _REAL_AI_BLOCKED() == run_budget.AI_DISABLED


def test_exec_dispatch_without_decision_config_uses_rule_mode():
	with patch("huf.ai.flow.nodes.routing.switch.exec_switch", return_value={"status": "success"}) as sw:
		assert rd.exec_router_decision(None, {}, {}, {}) == {"status": "success"}
	sw.assert_called_once()


def test_policy_mode_off_switch_follows_uncertain_next_without_calling_router():
	calls = []
	with patch.object(router_policy, "runtime_enabled", return_value=False):
		out = router_policy.exec_policy_route(None, {"id": "n"}, {"policy": "p"}, {}, [{"node_id": "a", "label": "A"}], "review", None, {}, router=lambda *a: calls.append(a))
	assert calls == [] and out["next_node_id"] == "review"


def test_policy_mode_switch_read_error_fails_closed():
	with patch.object(router_policy.frappe.db if router_policy.frappe.db else router_policy.frappe, "get_single_value", side_effect=RuntimeError, create=True):
		assert router_policy.runtime_enabled() is False


@pytest.mark.xfail(strict=True, reason="BUG R2#F4: backend-mode router.decision ignores Agent Settings.decision_runtime_enabled")
def test_backend_mode_honours_decision_runtime_switch():
	backend = FakeDecisionBackend()
	with patch.object(router_policy, "runtime_enabled", return_value=False):
		out = rd.exec_decision_route(cfg(), backend=backend)
	assert backend.call_count == 0 and out["next_node_id"] == "review"
