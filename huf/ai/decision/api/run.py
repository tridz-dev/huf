"""Decision Runtime API: run_decision and result serializers."""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from huf.ai.decision import service
from huf.ai.decision.api.external import _check_external_api_access, _is_external_api_caller
from huf.ai.decision.api.common import _is_admin, _json_arg, require_capability
from huf.ai.decision.types import (
	CandidateSource,
	DecisionOrigin,
	Option,
)


@rate_limit(key="policy", limit=60, seconds=60, ip_based=False, user_based=True)
def _enforce_external_rate_limit() -> None:
	"""60 calls per 60s per caller and policy (ad-hoc calls are keyed by caller alone)."""


@frappe.whitelist()
def run_decision(
	policy: str | None = None,
	definition: Any = None,
	decision_model: str | None = None,
	state: Any = None,
	candidates: Any = None,
	candidate_source: str | None = None,
	candidate_resolver_id: str | None = None,
	policy_version: str | None = None,
	pinned_deployment: str | None = None,
	latency_budget_ms: int | None = None,
	surface: str | None = None,
	origin_type: str = "Playground",
) -> dict:
	"""Run one decision for the Playground or a public-API caller.

	Thin, capability-checked wrapper around ``huf.ai.decision.service.run_policy`` --
	always ``mode="Manual"`` (the label the Playground/API path uses, PLAN.md §4.7 point
	4/service.py docstring) and always ``origin.owner_user = frappe.session.user``. Advise
	is never offered here (D18: "Not offered for ... the public API: the UI hides it and
	the server rejects it") -- there is no ``mode`` parameter at all, so a caller cannot
	even ask for it.

	Args:
		policy: ``Decision Policy`` docname. Mutually exclusive with ``definition``. Runs
			the resolved published version (or ``policy_version`` if pinned). Requires
			``decision.run``.
		definition: Ad-hoc policy JSON (mapping, or a JSON string -- see ``_json_arg``) in
			the shape ``huf.ai.decision.policy.validate_policy_data`` accepts. Mutually
			exclusive with ``policy``. Requires ``decision.author`` in addition to
			``decision.run`` (PLAN.md §3.5 "Permissions": "decision.run for published
			policies and ad-hoc" is the Playground copy, but ad-hoc authoring itself is
			gated by ``decision.author`` everywhere else in the plan -- §3.17's grants row
			for ``decision.author`` is "Playground with ad-hoc"; ``decision.run`` alone
			only ever names "published policies").
		decision_model: ``Decision Model`` docname. Required with ``definition``; optional
			override with ``policy``.
		state: Provider-visible state -- a mapping, or a JSON string encoding one (decoded
			via ``_json_arg`` the same way ``definition``/``candidates`` are). A policy's
			``state_bindings`` are looked up as dict keys, so a raw string state fails every
			binding lookup with ``POLICY_INVALID``.
		candidates: Closed candidate/option list for select/score questions -- a JSON
			string or list of ``{"id": ..., "description": ...}`` mappings.
		candidate_source: One of ``huf.ai.decision.types.CandidateSource`` values, required
			whenever ``candidates`` is non-empty and a select question is present.
		candidate_resolver_id: Declared provenance detail alongside ``candidate_source``.
		policy_version: Explicit ``Decision Policy Version`` docname (D10 pinning).
			Requires ``policy``.
		pinned_deployment: Narrow the chain to one ``Decision Deployment``. Requires
			``decision.admin`` (PLAN.md §3.5: "ad-hoc against a pinned deployment requires
			decision.admin" -- applied here to any pin, ad-hoc or not, since pinning a
			deployment is an admin-level override of the normal failover chain either way).
		latency_budget_ms: Overrides the surface default deadline.
		surface: Passed straight through to ``run_policy`` for its latency-budget lookup
			and telemetry (``Decision Call.surface``). Defaults to ``"API"`` when
			``origin_type == "API"``, else ``"Playground"`` -- there is no
			``Agent Decision Binding`` surface for a Manual call, so this is a free-form
			label, not one of the ``ADVISE_SURFACES``/latency-table names (Manual can never
			hit the Advise check, D18/§4.7 point 4).
		origin_type: ``"Playground"`` or ``"API"`` (``Decision Call.origin_type`` Select
			options that have no other required origin field, decision_call.json).

	Returns:
		JSON-safe dict: ``{"status", "decision_call", "fallback_action", "response"}``.
		``response`` mirrors ``ServiceResult.response`` (``DecisionResponse``) with answers,
		probabilities, confidence, gate result, resolved identity (provider / deployment /
		provider model id), failover chain, latency, tokens, cost -- everything PLAN.md
		§3.5 point 5 lists for the Playground result panel. Each answer's
		``backend_metadata`` (the closest thing to a "raw backend payload" that reaches
		this module -- see the persisted ``Decision Call.answer_json`` note in
		``huf.ai.decision.persistence``) is included only when the caller holds
		``decision.admin`` (PLAN.md §3.5: "Raw response (Advanced) only with
		decision.admin").

	Raises:
		frappe.PermissionError: missing ``decision.run`` (always required), missing
			``decision.author`` (ad-hoc ``definition``), or missing ``decision.admin``
			(``pinned_deployment``), missing policy ``allow_api_access`` for external API
			callers, or ad-hoc definitions not allowed over external API.
		frappe.ValidationError: bad ``origin_type``, or kill switch is off for external API.
		frappe.RateLimitExceededError: external API rate limit exceeded (60 requests per 60s
			per caller and policy, external callers only).
		ValueError: bad call shape, propagated from ``run_policy`` (both/neither of
			``policy``/``definition``, missing ``decision_model`` for ad-hoc, unresolvable
			policy/version/model, bad ``candidates``/``candidate_source`` shape).
	"""
	require_capability("decision.run")

	# External-ness comes from the request (Authorization header / no Desk session), never
	# from the caller-supplied origin_type (PLAN.md D17, D12, §3.12).
	is_external = _is_external_api_caller(origin_type)
	if is_external:
		# A self-declared internal origin cannot be honoured on an external request.
		origin_type = "API"
		if not service.is_runtime_enabled():
			frappe.local.response["http_status_code"] = 503
			frappe.throw(
				_("Decision runtime is currently disabled. Please contact your administrator."),
				frappe.ValidationError,
			)
		# After the kill switch so refused calls are not counted.
		_enforce_external_rate_limit()

	if origin_type not in ("Playground", "API"):
		frappe.throw(_("origin_type must be Playground or API"))

	if is_external:
		_check_external_api_access(policy)
		if definition is not None:
			frappe.throw(
				_("Ad-hoc policy definitions are not allowed over the external API. Use a published policy instead."),
				frappe.PermissionError,
			)

	decoded_definition = _json_arg(definition)
	if decoded_definition is not None:
		# Ad-hoc authoring is always decision.author, on top of the decision.run every
		# run_decision caller needs (PLAN.md §3.17 grants row for decision.author).
		require_capability("decision.author")

	if pinned_deployment:
		require_capability("decision.admin")

	decoded_candidates = _json_arg(candidates) or []
	if not isinstance(decoded_candidates, (list, tuple)):
		frappe.throw(_("candidates must be a list"))
	parsed_candidates = tuple(
		item if isinstance(item, Option) else Option(id=str(item["id"]), description=str(item.get("description", "")))
		for item in decoded_candidates
	)

	candidate_source_enum = CandidateSource(candidate_source) if candidate_source else None

	resolved_surface = surface or ("API" if origin_type == "API" else "Playground")

	origin = DecisionOrigin(origin_type=origin_type, owner_user=frappe.session.user)

	result = service.run_policy(
		policy=policy,
		definition=decoded_definition,
		decision_model=decision_model,
		state=_json_arg(state),
		candidates=parsed_candidates,
		candidate_source=candidate_source_enum,
		candidate_resolver_id=candidate_resolver_id,
		mode=service.MODE_MANUAL,
		surface=resolved_surface,
		origin=origin,
		policy_version=policy_version,
		pinned_deployment=pinned_deployment,
		latency_budget_ms=int(latency_budget_ms) if latency_budget_ms else None,
	)

	return _serialize_service_result(result, include_raw=_is_admin())


def _serialize_service_result(result: "service.ServiceResult", *, include_raw: bool) -> dict:
	status = result.status
	return {
		"status": status.value if hasattr(status, "value") else status,
		"decision_call": result.decision_call,
		"fallback_action": result.fallback_action,
		"response": _serialize_response(result.response, include_raw=include_raw),
	}


def _serialize_response(response: Any, *, include_raw: bool) -> dict | None:
	if response is None:
		return None
	return {
		"status": response.status.value if hasattr(response.status, "value") else response.status,
		"answers": {qid: _serialize_answer(answer, include_raw=include_raw) for qid, answer in response.answers.items()},
		"identity": _serialize_identity(response.identity),
		"requested_identity": _serialize_identity(response.requested_identity),
		"backend_adapter": response.backend_adapter,
		"requested_model": response.requested_model,
		"requested_model_version": response.requested_model_version,
		"resolved_model": response.resolved_model,
		"resolved_model_version": response.resolved_model_version,
		"usage": _serialize_usage(response.usage),
		"latency_ms": response.latency_ms,
		"error_code": response.error_code,
		"policy_fallback_action": response.policy_fallback_action,
		"gate_result": response.gate_result,
		"deployment_selection_source": response.deployment_selection_source,
		"deployment_fallback_count": response.deployment_fallback_count,
		"deployment_fallback_chain": list(response.deployment_fallback_chain),
	}


def _serialize_answer(answer: Any, *, include_raw: bool) -> dict:
	data = {
		"question_id": answer.question_id,
		"kind": answer.kind.value if hasattr(answer.kind, "value") else answer.kind,
		"value": answer.value,
		"probabilities": dict(answer.probabilities) if answer.probabilities else None,
		"confidence": answer.confidence,
	}
	if include_raw and answer.backend_metadata:
		data["backend_metadata"] = dict(answer.backend_metadata)
	return data


def _serialize_identity(identity: Any) -> dict:
	return {
		"model_class": identity.model_class,
		"model_family": identity.model_family,
		"canonical_model": identity.canonical_model,
		"canonical_version": identity.canonical_version,
		"provider": identity.provider,
		"deployment": identity.deployment,
		"provider_model_id": identity.provider_model_id,
	}


def _serialize_usage(usage: Any) -> dict:
	return {
		"input_tokens": usage.input_tokens,
		"output_tokens": usage.output_tokens,
		"cost": usage.measured_cost,
		"cost_source": usage.cost_source,
	}


# -- list_decision_models ---------------------------------------------------------------------
