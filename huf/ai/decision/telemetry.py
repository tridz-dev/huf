"""Redacted Decision Call telemetry records and sink integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from huf.ai.decision.types import CandidateSource, DecisionIdentity, DecisionOrigin, DecisionResponse, DecisionUsage


@dataclass(frozen=True, slots=True)
class DecisionCall:
	"""Normalized audit event; provider-visible state is absent unless explicitly enabled."""

	status: str
	policy_id: str
	policy_version: str | None
	policy_fingerprint: str
	surface: str
	backend_adapter: str | None
	requested_identity: DecisionIdentity
	resolved_identity: DecisionIdentity
	requested_model: str | None
	requested_model_version: str | None
	resolved_model: str | None
	resolved_model_version: str | None
	candidate_ids: tuple[str, ...]
	candidate_source: CandidateSource | None
	candidate_resolver_id: str | None
	deployment_selection_source: str | None = None
	deployment_fallback_count: int = 0
	answers: Mapping[str, Any] = field(default_factory=dict)
	usage: DecisionUsage = field(default_factory=DecisionUsage)
	latency_ms: float | None = None
	state_hash: str | None = None
	state_snapshot: Any | None = None
	gate_result: str | None = None
	policy_fallback_action: str | None = None
	error_code: str | None = None
	deployment_fallback_chain: tuple[str, ...] = ()
	mode: str | None = None
	origin_type: str | None = None
	resolved_deployment: str | None = None
	resolved_provider: str | None = None
	automation: str | None = None
	owner_user: str | None = None
	shadow_of: str | None = None
	agent: str | None = None
	agent_run: str | None = None
	conversation: str | None = None
	flow_run: str | None = None
	flow_node_id: str | None = None
	trace_id: str | None = None
	span_id: str | None = None
	parent_span_id: str | None = None


TelemetrySink = Callable[[DecisionCall], None]


def make_decision_call(
	request,
	response: DecisionResponse,
	*,
	state_hash: str | None,
	state_snapshot: Any | None = None,
	origin: DecisionOrigin | None = None,
	mode: str | None = None,
	resolved_deployment: str | None = None,
	resolved_provider: str | None = None,
) -> DecisionCall:
	"""Build an audit event without copying execution context or secrets."""
	questions = {item.id: item for item in request.policy.questions}
	return DecisionCall(
		status=response.status.value,
		policy_id=_safe_telemetry_label(request.policy.policy_id) or "unknown",
		policy_version=_safe_telemetry_label(request.policy.version),
		policy_fingerprint=request.policy.fingerprint,
		surface=_safe_telemetry_label(request.surface) or "generic",
		backend_adapter=_safe_telemetry_label(response.backend_adapter),
		requested_identity=response.requested_identity,
		resolved_identity=response.identity,
		requested_model=response.requested_model,
		requested_model_version=response.requested_model_version,
		resolved_model=response.resolved_model,
		resolved_model_version=response.resolved_model_version,
		candidate_ids=tuple(_safe_telemetry_label(item) for item in dict.fromkeys(
			[option.id for question in request.policy.questions if question.id in questions for option in question.options]
			+ [candidate.id for candidate in request.candidates]
		) if _safe_telemetry_label(item) is not None),
		candidate_source=request.candidate_source,
		candidate_resolver_id=_safe_telemetry_label(request.candidate_resolver_id),
		deployment_selection_source=response.deployment_selection_source,
		deployment_fallback_count=response.deployment_fallback_count,
		answers=response.answers,
		usage=response.usage,
		latency_ms=response.latency_ms,
		state_hash=state_hash,
		state_snapshot=state_snapshot,
		gate_result=response.gate_result,
		policy_fallback_action=response.policy_fallback_action,
		error_code=response.error_code,
		deployment_fallback_chain=response.deployment_fallback_chain,
		mode=mode,
		origin_type=origin.origin_type if origin else None,
		resolved_deployment=resolved_deployment,
		resolved_provider=resolved_provider,
		automation=origin.automation if origin else None,
		owner_user=origin.owner_user if origin else None,
		shadow_of=origin.shadow_of if origin else None,
		agent=origin.agent if origin else None,
		agent_run=origin.agent_run if origin else None,
		conversation=origin.conversation if origin else None,
		flow_run=origin.flow_run if origin else None,
		flow_node_id=origin.flow_node_id if origin else None,
		**_trace_ids(),
	)


def _safe_telemetry_label(value: str | None) -> str | None:
	if value is None or not isinstance(value, str) or not value or len(value) > 128 or not value.isascii():
		return None
	allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ._:/@+-"
	if not value.isprintable() or any(char not in allowed for char in value):
		return None
	words = set(value.lower().replace("-", " ").replace("_", " ").split())
	if words & {"token", "secret", "password", "credential", "authorization", "bearer", "apikey", "api"}:
		return None
	return value


def _trace_ids() -> dict:
	"""Trace identity for the Decision Call row; empty when untraced or observability is off."""
	try:
		from huf.ai.observability import propagation

		return propagation.child_ids()
	except Exception:  # noqa: BLE001 - telemetry must never fail a decision
		return {}
