"""Shared builders for the Decision regression tests (pure, no Frappe site)."""

from __future__ import annotations

from huf.ai.decision.types import (
	CandidateSource,
	DecisionAnswer,
	DecisionIdentity,
	DecisionPolicy,
	DecisionRequest,
	DecisionResponse,
	DecisionStatus,
	Option,
	Question,
	QuestionKind,
	StateBinding,
)


def select_question(*ids: str, allow_none: bool = False) -> Question:
	ids = ids or ("billing", "shipping")
	return Question(
		id="route",
		kind=QuestionKind.SELECT,
		instructions="Choose the best route",
		options=tuple(Option(i) for i in ids),
		allow_none=allow_none,
	)


def policy(*questions: Question, **kwargs) -> DecisionPolicy:
	kwargs.setdefault("state_bindings", (StateBinding("request", "$"),))
	return DecisionPolicy(policy_id="regression", questions=questions or (select_question(),), **kwargs)


def request(*questions: Question, state=None, **kwargs) -> DecisionRequest:
	kwargs.setdefault("candidate_source", CandidateSource.POLICY_OPTIONS)
	policy_fields = {k: kwargs.pop(k) for k in ("minimum_confidence", "fallback_action", "max_state_bytes") if k in kwargs}
	return DecisionRequest(
		policy=policy(*questions, **policy_fields), state={"message": "help"} if state is None else state, **kwargs
	)


def answer(value, confidence=0.9, kind=QuestionKind.SELECT, qid="route") -> DecisionAnswer:
	return DecisionAnswer(qid, kind, value, confidence=confidence)


def success(value="billing", confidence=0.9, qid="route") -> DecisionResponse:
	return DecisionResponse(
		status=DecisionStatus.SUCCESS,
		identity=DecisionIdentity(canonical_model="Jev 1.13"),
		answers={qid: answer(value, confidence, qid=qid)},
	)


class RawBackend:
	"""Backend returning (or raising) exactly what it is told; counts calls."""

	def __init__(self, response=None, exc: Exception | None = None, capabilities=None):
		from huf.ai.decision.backends.fake import FakeDecisionBackend

		self._caps = capabilities or FakeDecisionBackend().capabilities()
		self.response, self.exc, self.call_count = response, exc, 0

	@classmethod
	def adapter_id(cls) -> str:
		return "raw"

	def capabilities(self):
		return self._caps

	def evaluate(self, request):
		self.call_count += 1
		if self.exc is not None:
			raise self.exc
		return self.response
