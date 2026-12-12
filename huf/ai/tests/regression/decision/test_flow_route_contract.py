"""resolve_decision_route: abstain/uncertain routing and threshold edge cases."""

from __future__ import annotations

import pytest

from huf.ai.decision.flow_router import resolve_decision_route
from huf.ai.decision.types import DecisionResponse, DecisionStatus
from huf.ai.flow.nodes.routing.router_decision import _confidence

from ._builders import answer, success

IDS = {"billing", "shipping"}


def route(response, **kw):
	kw.setdefault("uncertain_next", "review")
	return resolve_decision_route(response, candidate_node_ids=IDS, **kw)


def test_selected_branch():
	assert route(success("billing")) == {"status": "success", "next_node_id": "billing", "reason": "decision_selected"}


@pytest.mark.parametrize("status", [s for s in DecisionStatus if s != DecisionStatus.SUCCESS])
def test_every_non_success_status_goes_uncertain(status):
	out = route(DecisionResponse(status=status, error_code="X"))
	assert out == {"status": "uncertain", "next_node_id": "review", "reason": "X"}


def test_failure_without_error_code_has_default_reason():
	assert route(DecisionResponse(status=DecisionStatus.FAILED))["reason"] == "decision_failed"


def test_success_with_no_answers_is_uncertain():
	out = route(DecisionResponse(status=DecisionStatus.SUCCESS, answers={}))
	assert out["reason"] == "decision_missing_answer"


@pytest.mark.parametrize("value", ["none", "nope", "", None, 5, 0.5, ["billing"], {"a": 1}])
def test_abstain_or_foreign_value_is_invalid_route(value):
	out = route(success(value))
	assert (out["status"], out["next_node_id"], out["reason"]) == ("uncertain", "review", "decision_invalid_route")


def test_no_uncertain_next_yields_none_target():
	assert route(success("zzz"), uncertain_next=None)["next_node_id"] is None


def test_empty_candidate_set_never_selects():
	out = resolve_decision_route(success("billing"), candidate_node_ids=set(), uncertain_next="r")
	assert out["status"] == "uncertain"


def test_missing_confidence_below_threshold_gate_is_uncertain():
	assert route(success("billing", None), minimum_confidence=0.5)["reason"] == "decision_low_confidence"


@pytest.mark.parametrize("conf,expected", [(0.5, "success"), (0.4999, "uncertain"), (1.0, "success"), (0.0, "uncertain")])
def test_threshold_boundary_is_inclusive(conf, expected):
	assert route(success("billing", conf), minimum_confidence=0.5)["status"] == expected


def test_zero_threshold_accepts_zero_confidence():
	assert route(success("billing", 0.0), minimum_confidence=0.0)["status"] == "success"


def test_label_mapping_is_case_and_space_insensitive_and_candidate_bound():
	labels = {" Sales ": "billing", "ghost": "not_a_candidate"}
	assert route(success("sales"), branch_labels=labels)["next_node_id"] == "billing"
	assert route(success("ghost"), branch_labels=labels)["reason"] == "decision_invalid_route"


def test_label_with_non_string_key_is_ignored():
	assert route(success("billing"), branch_labels={1: "shipping"})["next_node_id"] == "billing"


def test_confidence_parser_blanks_and_garbage():
	assert _confidence(None) is None and _confidence("") is None and _confidence("abc") is None
	assert _confidence("0.7") == 0.7


@pytest.mark.xfail(strict=True, reason="BUG R2#F3: NaN minimum_confidence makes the low-confidence gate fail open")
def test_nan_threshold_does_not_fail_open():
	out = route(success("billing", 0.1), minimum_confidence=float("nan"))
	assert out["status"] == "uncertain"


@pytest.mark.xfail(strict=True, reason="BUG R2#F3: _confidence('nan') returns NaN instead of None/rejection")
def test_confidence_parser_rejects_nan_string():
	value = _confidence("nan")
	assert value is None


def test_answer_model_rejects_nan_and_out_of_range_confidence():
	for bad in (float("nan"), -0.1, 1.5):
		with pytest.raises(ValueError):
			answer("billing", bad)
