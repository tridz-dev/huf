"""Jev/System One semantic backend with provider transport kept injectable."""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from huf.ai.decision.types import (
	DecisionAnswer,
	DecisionBackendRequest,
	DecisionCapabilities,
	DecisionIdentity,
	DecisionResponse,
	DecisionStatus,
	DecisionUsage,
	DeploymentSpec,
	QuestionKind,
)

# Family defaults: honest limits of the Jev System One primitive translation itself,
# independent of any one deployment's identity/provider. Not provider-specific values.
_FAMILY_CAPABILITIES = DecisionCapabilities(
	primitives=frozenset(QuestionKind),
	parallel_questions=True,
	probabilities=True,
	confidence=True,
	input_modalities=frozenset({"text", "json"}),
)


def _reported_cost(value: Any) -> float | None:
	"""A provider-reported ``usage.cost`` (0 is a real value on free tiers); None when absent or unusable."""
	if isinstance(value, bool) or not isinstance(value, (int, float)):
		return None
	cost = float(value)
	return cost if math.isfinite(cost) and cost >= 0 else None


class JevTransport(Protocol):
	def __call__(self, payload: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]: ...


class SystemOneBackend:
	"""Translate HUF primitives to Jev ``noul``, ``choice``, and ``score``.

	Carries no hardcoded provider/deployment identity: a zero-argument instance is
	registry-safe but "unconfigured" (its ``identity`` fields are all ``None`` except the
	family markers, and its transport raises on use). Real identity and capabilities come
	from ``from_deployment`` (deployment-driven, the normal registry path) or
	``from_environment`` (local dev/test convenience against OpenCode Zen).
	"""

	def __init__(
		self,
		*,
		transport: JevTransport | None = None,
		identity: DecisionIdentity | None = None,
		capabilities: DecisionCapabilities | None = None,
	):
		self.transport = transport or self._unconfigured_transport
		self.identity = identity or DecisionIdentity(model_class="System One", model_family="Jev")
		self._capabilities = capabilities or _FAMILY_CAPABILITIES

	@classmethod
	def from_deployment(cls, spec: DeploymentSpec, transport: JevTransport) -> "SystemOneBackend":
		"""Build a deployment-configured instance.

		``spec.identity`` (a ``DecisionIdentity``) supplies provider/deployment/model identity;
		``spec.effective_capabilities`` is already the AND of family defaults and deployment
		flags (computed by the deployment loader, huf/ai/decision/ops/deployment_loader.py, T2A.09)
		and is used as-is here rather than re-intersected.
		"""
		return cls(transport=transport, identity=spec.identity, capabilities=spec.effective_capabilities)

	@classmethod
	def from_environment(cls, **kwargs):
		"""Construct the configured OpenCode Zen deployment from local environment secrets.

		Dev/test convenience only; production instantiation goes through ``from_deployment``.
		"""
		identity = DecisionIdentity(
			model_class="System One",
			model_family="Jev",
			canonical_model="Jev 1.13",
			canonical_version="1.13",
			provider="OpenCode Zen",
			deployment="Jev 1.13 @ OpenCode Zen",
			provider_model_id="jev-1.13-free",
		)
		return cls(transport=opencode_zen_transport_from_env(), identity=identity, **kwargs)

	@classmethod
	def adapter_id(cls) -> str:
		return "jev_system_one"

	def capabilities(self) -> DecisionCapabilities:
		return self._capabilities

	def evaluate(self, request: DecisionBackendRequest) -> DecisionResponse:
		payload = {
			"model": self.identity.provider_model_id,
			"state": request.state if isinstance(request.state, str) else json.dumps(request.state, ensure_ascii=False),
			"questions": {question.id: self._question_payload(question) for question in request.policy.questions},
		}
		try:
			status_code, raw = self.transport(payload)
		except TimeoutError:
			return self._failure(request, DecisionStatus.TIMEOUT)
		except PermissionError:
			return self._failure(request, DecisionStatus.AUTHENTICATION_FAILED)
		except Exception:
			return self._failure(request, DecisionStatus.UNAVAILABLE)
		detail = raw.get("error_summary") if isinstance(raw, Mapping) and not 200 <= status_code < 300 else None
		if status_code in (401, 403):
			return self._failure(request, DecisionStatus.AUTHENTICATION_FAILED, detail)
		if status_code == 429:
			return self._failure(request, DecisionStatus.RATE_LIMITED, detail)
		if status_code >= 500:
			return self._failure(request, DecisionStatus.UNAVAILABLE, detail)
		if status_code < 200 or status_code >= 300 or not isinstance(raw, Mapping):
			return self._failure(request, DecisionStatus.INVALID_RESPONSE, detail)
		try:
			answers = {
				question.id: self._normalize_answer(question, raw["answers"][question.id])
				for question in request.policy.questions
			}
			usage_data = raw.get("usage") or {}
			cost = _reported_cost(usage_data.get("cost"))
			usage = DecisionUsage(
				input_tokens=usage_data.get("input_tokens"),
				output_tokens=usage_data.get("output_tokens"),
				measured_cost=cost,
				cost_source="provider_reported" if cost is not None else None,
			)
		except (KeyError, TypeError, ValueError, IndexError):
			return self._failure(request, DecisionStatus.INVALID_RESPONSE)
		return DecisionResponse(
			status=DecisionStatus.SUCCESS,
			answers=answers,
			identity=self.identity,
			backend_adapter=self.adapter_id(),
			requested_model=self.identity.canonical_model,
			requested_model_version=self.identity.canonical_version,
			resolved_model=self.identity.canonical_model,
			resolved_model_version=self.identity.canonical_version,
			usage=usage,
		)

	@staticmethod
	def _unconfigured_transport(payload: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]:
		"""Registry-safe default; deployment resolution must inject provider transport."""
		raise ConnectionError("Jev deployment transport is not configured")

	def _question_payload(self, question) -> dict[str, Any]:
		if question.kind == QuestionKind.JUDGE:
			return {"type": "noul", "instructions": question.instructions}
		if question.kind == QuestionKind.SELECT:
			return {
				"type": "choice",
				"instructions": question.instructions,
				"criteria": {option.id: option.description for option in question.options},
			}
		return {
			"type": "score",
			"instructions": question.instructions,
			"criteria": [option.description or option.id for option in question.options],
		}

	def _normalize_answer(self, question, raw: Mapping[str, Any]) -> DecisionAnswer:
		if not isinstance(raw, Mapping):
			raise ValueError("Jev answer must be an object")
		confidence = raw.get("confidence")
		probabilities = raw.get("probabilities")
		if probabilities is not None and not isinstance(probabilities, Mapping):
			raise ValueError("Jev probabilities must be an object")
		if question.kind == QuestionKind.JUDGE:
			return DecisionAnswer(question.id, question.kind, float(raw["noul"]), confidence=confidence)
		if question.kind == QuestionKind.SELECT:
			return DecisionAnswer(
				question.id, question.kind, str(raw["choice"]),
				probabilities=dict(probabilities) if probabilities is not None else None,
				confidence=confidence,
			)
		levels = list(question.options)
		if probabilities:
			index = max(probabilities, key=lambda key: float(probabilities[key]))
		else:
			index = str(round(float(raw["score"])))
		if not str(index).isdigit() or int(index) >= len(levels):
			raise ValueError("Jev score level is outside the HUF rubric")
		mapped_probabilities = {
			levels[int(key)].id: float(value)
			for key, value in (probabilities or {}).items()
			if str(key).isdigit() and int(key) < len(levels)
		}
		return DecisionAnswer(
			question.id, question.kind, levels[int(index)].id,
			probabilities=mapped_probabilities or None,
			confidence=confidence,
		)

	def _failure(
		self, request: DecisionBackendRequest, status: DecisionStatus, detail: str | None = None
	) -> DecisionResponse:
		return DecisionResponse(
			status=status, identity=self.identity, backend_adapter=self.adapter_id(), error_detail=detail
		)


# Back-compat alias: registry/hooks and seeded family data reference "jev_system_one";
# keep the old class name importable while the class itself is now provider-neutral.
JevSystemOneBackend = SystemOneBackend


def opencode_zen_transport_from_env(*, api_key: str | None = None, endpoint: str = "https://opencode.ai/zen/v1/systemone", timeout: float = 30.0, opener=None) -> JevTransport:
	"""Build an environment-gated OpenCode Zen transport without exposing credentials."""
	import os
	from urllib.error import HTTPError, URLError
	from urllib.request import Request, urlopen

	key = api_key or os.environ.get("OPENCODE_API_KEY")
	if not key:
		raise RuntimeError("OPENCODE_API_KEY is required for the live Jev deployment")
	request_opener = opener or urlopen

	def transport(payload: Mapping[str, Any]) -> tuple[int, Mapping[str, Any]]:
		request = Request(endpoint, data=json.dumps(payload).encode("utf-8"), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "HUF-Decision-Runtime/1.0"}, method="POST")
		try:
			with request_opener(request, timeout=timeout) as response:
				return int(response.status), json.loads(response.read().decode("utf-8"))
		except HTTPError as exc:
			from huf.ai.decision.transports.error_summary import MAX_BODY_BYTES, summarize_http_error

			try:
				raw = exc.read(MAX_BODY_BYTES)
			except Exception:
				raw = b""
			return int(exc.code), {"error_summary": summarize_http_error(int(exc.code), raw, {"Authorization": key})}
		except URLError as exc:
			raise ConnectionError("OpenCode Zen transport unavailable") from exc

	return transport
