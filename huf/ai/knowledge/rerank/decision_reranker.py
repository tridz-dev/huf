"""Decision Runtime reranker: ask a Decision Policy to pick the most relevant candidates.

The policy is a ``Decision Policy`` document (``provider_options["policy_name"]``, or the
config ``model`` when unset) and the adapter is ``provider_options["backend"]``. Two
modes, following the Decision Runtime binding semantics:

- ``Shadow`` (default): the decision runs and is logged, but the first-stage order is kept
  (``skipped_reason="shadow"``).
- ``Enforce``: the decision's ranking is used.

This reranker never blocks search: any failure (missing runtime, missing policy, backend
error) declines with a ``skipped_reason`` so the pipeline keeps the first-stage order.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import frappe

from .base import RerankBudget, RerankConfig, Reranker, RerankResult, Scored

SURFACE = "knowledge_rerank"
MAX_CANDIDATE_CHARS = 1000
_DISABLED_POLICY = "Decision Policy {0} is disabled"
_log = logging.getLogger("huf.knowledge.rerank")


def decision_runtime_available() -> bool:
	try:
		import huf.ai.decision
	except ImportError:
		return False
	return True


def load_policy(policy_name: str):
	"""Parse an enabled ``Decision Policy`` document into a ``DecisionPolicy``."""
	from huf.ai.decision.policy import validate_policy_data

	doc = frappe.get_doc("Decision Policy", policy_name)
	if not doc.get("enabled"):
		raise ValueError(_DISABLED_POLICY.format(policy_name))
	return validate_policy_data(json.loads(doc.definition_json or "{}"))


def _scores_from_response(response: Any, candidate_ids: list[str]) -> list[Scored] | None:
	"""Rank candidates from the first answer's probabilities (or its chosen value).

	Returns ``None`` when the response carries no answer that names a known candidate.
	"""
	answers = list(getattr(response, "answers", {}).values())
	if not answers:
		return None
	answer = answers[0]
	weights = dict(getattr(answer, "probabilities", None) or {})
	chosen = getattr(answer, "value", None)
	if isinstance(chosen, str) and chosen in candidate_ids:
		weights.setdefault(chosen, 1.0)
	scored = [
		Scored(index=candidate_ids.index(option), score=float(weight))
		for option, weight in weights.items()
		if option in candidate_ids
	]
	scored.sort(key=lambda s: (-s.score, s.index))
	return scored or None


class DecisionReranker(Reranker):
	def __init__(self):
		self.policy_name: str | None = None
		self.backend: str | None = None
		self.mode: str = "Shadow"

	def configure(self, config: RerankConfig) -> None:
		options = config.provider_options or {}
		self.policy_name = options.get("policy_name") or config.model
		self.backend = options.get("backend")
		self.mode = "Enforce" if str(options.get("mode", "Shadow")).lower() == "enforce" else "Shadow"

	def rerank(self, query: str, candidates: list[str], top_n: int, budget: RerankBudget) -> RerankResult:
		if not candidates:
			return RerankResult()
		if not decision_runtime_available():
			return RerankResult(skipped_reason="decision_runtime_unavailable")
		if not self.policy_name or not self.backend:
			return RerankResult(skipped_reason="not_configured")
		started = time.monotonic()
		try:
			scored = self._decide(query, candidates)
		except Exception:  # noqa: BLE001 - never block search on the decision path
			_log.exception("decision reranker failed; keeping first-stage order")
			return RerankResult(skipped_reason="decision_error")
		latency = (time.monotonic() - started) * 1000.0
		if scored is None:
			return RerankResult(latency_ms=latency, skipped_reason="no_decision")
		if self.mode != "Enforce":
			return RerankResult(latency_ms=latency, skipped_reason="shadow")
		return RerankResult(scored=scored[: max(0, top_n)], latency_ms=latency)

	def _decide(self, query: str, candidates: list[str]) -> list[Scored] | None:
		from huf.ai.decision import DecisionRequest, DecisionRuntime, Option

		policy = load_policy(self.policy_name)
		options = tuple(
			Option(id=str(index), description=text[:MAX_CANDIDATE_CHARS])
			for index, text in enumerate(candidates)
		)
		request = DecisionRequest(
			policy=policy,
			state={"query": query[:MAX_CANDIDATE_CHARS]},
			surface=SURFACE,
			candidates=options,
		)
		response = DecisionRuntime().evaluate(request, self.backend)
		return _scores_from_response(response, [option.id for option in options])
