"""DecisionRuntime contract edge cases: empty candidates, bad answers, provider errors, gates."""

from __future__ import annotations

import pytest

from huf.ai.decision.runtime import DecisionRuntime
from huf.ai.decision.types import (
	CandidateSource,
	DecisionAnswer,
	DecisionResponse,
	DecisionStatus,
	Option,
	QuestionKind,
)

from ._builders import RawBackend, answer, request, select_question, success


def run(req, backend):
	return DecisionRuntime().evaluate(req, backend)


def test_happy_path_accepts_and_calls_backend_once():
	backend = RawBackend(success("billing"))
	resp = run(request(), backend)
	assert resp.status == DecisionStatus.SUCCESS and backend.call_count == 1 and resp.gate_result == "accepted"


def test_unregistered_backend_name_fails_safely():
	resp = run(request(), "no-such-backend")
	assert resp.status == DecisionStatus.FAILED and resp.answers == {}


def test_provider_exception_text_never_reaches_response():
	resp = run(request(), RawBackend(exc=RuntimeError("Bearer sk-abc123SECRET")))
	assert resp.status == DecisionStatus.FAILED and resp.error_code == "DECISION_FAILED"
	assert "sk-abc123" not in repr(resp)


@pytest.mark.parametrize("bad", [None, "billing", {"route": "billing"}, 42])
def test_backend_returning_non_response_is_invalid(bad):
	assert run(request(), RawBackend(bad)).error_code == "DECISION_INVALID_RESPONSE"


def test_missing_and_extra_answers_are_invalid():
	assert run(request(), RawBackend(DecisionResponse(status=DecisionStatus.SUCCESS, answers={}))).error_code == "DECISION_INVALID_RESPONSE"
	extra = DecisionResponse(status=DecisionStatus.SUCCESS, answers={"route": answer("billing"), "x": answer("a", qid="x")})
	assert run(request(), RawBackend(extra)).error_code == "DECISION_INVALID_RESPONSE"


def test_answer_keyed_under_wrong_question_id_is_invalid():
	resp = DecisionResponse(status=DecisionStatus.SUCCESS, answers={"route": answer("billing", qid="other")})
	assert run(request(), RawBackend(resp)).error_code == "DECISION_INVALID_RESPONSE"


def test_answer_kind_mismatch_is_invalid():
	resp = DecisionResponse(status=DecisionStatus.SUCCESS, answers={"route": answer(0.5, kind=QuestionKind.JUDGE)})
	assert run(request(), RawBackend(resp)).error_code == "DECISION_INVALID_RESPONSE"


@pytest.mark.parametrize("value", ["refunds", "", None, 7, ["billing"]])
def test_select_value_outside_options_is_candidate_invalid(value):
	assert run(request(), RawBackend(success(value))).error_code == "DECISION_CANDIDATE_INVALID"


def test_abstain_none_allowed_only_when_question_allows_it():
	abstain = success("none")
	assert run(request(select_question(allow_none=True)), RawBackend(abstain)).status == DecisionStatus.SUCCESS
	assert run(request(select_question(allow_none=False)), RawBackend(abstain)).error_code == "DECISION_CANDIDATE_INVALID"


def test_probabilities_outside_options_rejected():
	bad = DecisionAnswer("route", QuestionKind.SELECT, "billing", probabilities={"billing": 0.5, "ghost": 0.5}, confidence=0.9)
	resp = DecisionResponse(status=DecisionStatus.SUCCESS, answers={"route": bad})
	assert run(request(), RawBackend(resp)).error_code == "DECISION_CANDIDATE_INVALID"


@pytest.mark.parametrize(
	"status,code",
	[
		(DecisionStatus.TIMEOUT, "DECISION_TIMEOUT"),
		(DecisionStatus.UNAVAILABLE, "DECISION_PROVIDER_UNAVAILABLE"),
		(DecisionStatus.RATE_LIMITED, "DECISION_RATE_LIMITED"),
		(DecisionStatus.AUTHENTICATION_FAILED, "DECISION_AUTHENTICATION_FAILED"),
		(DecisionStatus.INVALID_RESPONSE, "DECISION_INVALID_RESPONSE"),
		(DecisionStatus.FAILED, "DECISION_FAILED"),
	],
)
def test_provider_error_statuses_map_to_stable_codes_and_drop_answers(status, code):
	resp = run(request(), RawBackend(DecisionResponse(status=status, answers={"route": answer("billing")}, error_detail="Authorization: Bearer abc")))
	assert (resp.status, resp.error_code, resp.answers) == (status, code, {})


def test_empty_candidate_list_with_policy_options_is_fine():
	assert run(request(candidates=()), RawBackend(success("billing"))).status == DecisionStatus.SUCCESS


def test_select_without_candidate_provenance_is_rejected():
	assert run(request(candidate_source=None), RawBackend(success("billing"))).error_code == "DECISION_CANDIDATE_INVALID"


def test_candidates_with_policy_options_provenance_rejected():
	req = request(candidates=(Option("billing"), Option("shipping")))
	assert run(req, RawBackend(success("billing"))).error_code == "DECISION_CANDIDATE_INVALID"


def test_duplicate_candidate_ids_rejected():
	req = request(candidates=(Option("billing"), Option("billing")), candidate_source=CandidateSource.MODEL_SUPPLIED_CANDIDATES, candidate_resolver_id="decide_tool")
	assert run(req, RawBackend(success("billing"))).error_code == "DECISION_CANDIDATE_INVALID"


def test_candidates_must_cover_question_options_and_need_resolver_id():
	cands = (Option("billing"),)
	src = CandidateSource.MODEL_SUPPLIED_CANDIDATES
	assert run(request(candidates=cands, candidate_source=src), RawBackend(success("billing"))).error_code == "DECISION_CANDIDATE_INVALID"
	req = request(candidates=cands, candidate_source=src, candidate_resolver_id="decide_tool")
	assert run(req, RawBackend(success("billing"))).error_code == "DECISION_CANDIDATE_INVALID"


def test_candidate_limit_exceeded():
	from dataclasses import replace

	from huf.ai.decision.backends.fake import FakeDecisionBackend

	caps = replace(FakeDecisionBackend().capabilities(), max_candidates_per_select=1)
	assert run(request(), RawBackend(success("billing"), capabilities=caps)).error_code == "DECISION_CANDIDATE_LIMIT_EXCEEDED"


@pytest.mark.parametrize("conf,gate", [(0.8, "accepted"), (0.79, "uncertain"), (None, "uncertain")])
def test_confidence_gate_threshold(conf, gate):
	resp = run(request(minimum_confidence=0.8), RawBackend(success("billing", conf)))
	assert resp.status == DecisionStatus.SUCCESS and resp.gate_result == gate


@pytest.mark.parametrize("bad", [float("nan"), -0.1, 1.01, float("inf")])
def test_policy_rejects_out_of_range_or_nan_threshold(bad):
	with pytest.raises(ValueError):
		request(minimum_confidence=bad)


def test_oversized_state_is_rejected_before_backend():
	backend = RawBackend(success("billing"))
	resp = run(request(state={"blob": "x" * 5000}, max_state_bytes=100), backend)
	assert resp.error_code == "DECISION_STATE_TOO_LARGE" and backend.call_count == 0


def test_state_secrets_are_redacted_before_backend():
	seen = {}

	class Spy(RawBackend):
		def evaluate(self, req):
			seen["state"] = req.state
			return super().evaluate(req)

	run(request(state={"api_key": "sk-1", "note": "hi", "nested": {"password": "p"}}), Spy(success("billing")))
	assert "sk-1" not in repr(seen["state"]) and seen["state"]["request"]["nested"]["password"] == "[REDACTED]"
	assert seen["state"]["request"]["note"] == "hi"


@pytest.mark.xfail(strict=True, reason="BUG R2#F9: state redaction masks benign keys like max_tokens/token_count")
def test_benign_token_counts_are_not_redacted():
	seen = {}

	class Spy(RawBackend):
		def evaluate(self, req):
			seen["state"] = req.state
			return super().evaluate(req)

	run(request(state={"max_tokens": 5}), Spy(success("billing")))
	assert seen["state"]["request"]["max_tokens"] == 5
