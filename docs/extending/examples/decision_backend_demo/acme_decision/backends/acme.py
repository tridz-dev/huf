"""Acme Judge backend: judge and select questions over the System One wire."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from huf.ai.decision.types import (
	DecisionAnswer,
	DecisionBackendRequest,
	DecisionCapabilities,
	DecisionIdentity,
	DecisionResponse,
	DecisionStatus,
	DecisionUsage,
	QuestionKind,
)

_CAPABILITIES = DecisionCapabilities(
	primitives=frozenset({QuestionKind.SELECT, QuestionKind.JUDGE}),
	parallel_questions=True,
	probabilities=False,
	confidence=False,
	input_modalities=frozenset({"text", "json"}),
)


@dataclass
class AcmeJudgeBackend:
	transport: Any  # a DecisionTransport (or any callable with the same contract)
	identity: DecisionIdentity
	_capabilities: DecisionCapabilities = _CAPABILITIES

	@classmethod
	def adapter_id(cls) -> str:
		return "acme_judge"

	@classmethod
	def from_deployment(cls, spec, transport):
		# Take identity and the effective capabilities from the deployment.
		return cls(transport=transport, identity=spec.identity, _capabilities=spec.effective_capabilities)

	def capabilities(self) -> DecisionCapabilities:
		return self._capabilities

	def healthcheck(self) -> bool:
		check = getattr(self.transport, "healthcheck", None)
		if not callable(check):
			return True
		ok, _reason = check()
		return bool(ok)

	def evaluate(self, request: DecisionBackendRequest) -> DecisionResponse:
		payload = _to_system_one(request, self.identity)
		try:
			status, body = self.transport(payload)
		except TimeoutError:
			return self._failure(DecisionStatus.TIMEOUT)
		except PermissionError:
			return self._failure(DecisionStatus.AUTHENTICATION_FAILED)
		except Exception:
			return self._failure(DecisionStatus.UNAVAILABLE)
		return _from_system_one(status, body, request, self.identity, self.adapter_id())

	def _failure(self, status: DecisionStatus) -> DecisionResponse:
		return DecisionResponse(status=status, identity=self.identity, backend_adapter=self.adapter_id())


def _to_system_one(request: DecisionBackendRequest, identity: DecisionIdentity) -> dict[str, Any]:
	state = request.state if isinstance(request.state, str) else json.dumps(request.state, ensure_ascii=False)
	questions: dict[str, Any] = {}
	for question in request.policy.questions:
		if question.kind == QuestionKind.JUDGE:
			questions[question.id] = {"type": "noul", "instructions": question.instructions}
		elif question.kind == QuestionKind.SELECT:
			questions[question.id] = {
				"type": "choice",
				"instructions": question.instructions,
				"criteria": {option.id: option.description for option in question.options},
			}
		else:
			raise ValueError(f"Acme Judge does not support {question.kind.value} questions")
	return {"model": identity.provider_model_id, "state": state, "questions": questions}


def _from_system_one(status, body, request, identity, adapter_id) -> DecisionResponse:
	def failed(code: DecisionStatus) -> DecisionResponse:
		return DecisionResponse(status=code, identity=identity, backend_adapter=adapter_id)

	if status in (401, 403):
		return failed(DecisionStatus.AUTHENTICATION_FAILED)
	if status == 429:
		return failed(DecisionStatus.RATE_LIMITED)
	if status >= 500:
		return failed(DecisionStatus.UNAVAILABLE)
	if not 200 <= status < 300 or not isinstance(body, Mapping):
		return failed(DecisionStatus.INVALID_RESPONSE)
	try:
		answers = {}
		for question in request.policy.questions:
			raw = body["answers"][question.id]
			value = float(raw["noul"]) if question.kind == QuestionKind.JUDGE else str(raw["choice"])
			answers[question.id] = DecisionAnswer(question.id, question.kind, value)
		usage = body.get("usage") or {}
		return DecisionResponse(
			status=DecisionStatus.SUCCESS,
			answers=answers,
			identity=identity,
			backend_adapter=adapter_id,
			requested_model=identity.canonical_model,
			resolved_model=identity.canonical_model,
			usage=DecisionUsage(input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens")),
		)
	except (KeyError, TypeError, ValueError):
		return failed(DecisionStatus.INVALID_RESPONSE)
