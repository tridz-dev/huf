"""Decision Runtime API: run_decision and result serializers."""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit

from huf.ai.decision import service
from huf.ai.decision.api.external import _check_external_api_access, _is_external_api_caller
from huf.ai.decision.api.common import (
	_is_admin,
	_json_arg,
	check_agent_run_owner,
	json_arg_or_400,
	require_capability,
)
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
	idempotency_key: str | None = None,
	origin_ref: str | None = None,
	agent_run: str | None = None,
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
		idempotency_key: Optional client key. A repeat by the same user returns the stored
			call (``idempotent_replay: true``) instead of running again.
		origin_ref / agent_run: Optional provenance stamped onto the Decision Call.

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

	replay = find_replay(frappe.session.user, idempotency_key)
	if replay is not None:
		return replay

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

	check_agent_run_owner(agent_run)
	decoded_definition = json_arg_or_400(definition, "definition")
	if decoded_definition is not None:
		# Ad-hoc authoring is always decision.author, on top of the decision.run every
		# run_decision caller needs (PLAN.md §3.17 grants row for decision.author).
		require_capability("decision.author")

	if pinned_deployment:
		require_capability("decision.admin")

	decoded_candidates = json_arg_or_400(candidates, "candidates") or []
	if not isinstance(decoded_candidates, (list, tuple)):
		frappe.throw(_("candidates must be a list"))
	try:
		parsed_candidates = tuple(
			item if isinstance(item, Option) else Option(id=str(item["id"]), description=str(item.get("description", "")))
			for item in decoded_candidates
		)
		candidate_source_enum = CandidateSource(candidate_source) if candidate_source else None
	except (KeyError, TypeError, AttributeError, ValueError):
		_bad_request(_("candidates must be {id, description} objects and candidate_source a known source."))
	if candidate_source_enum is None and not parsed_candidates:
		# No caller-supplied list: select questions draw on the policy's own options.
		candidate_source_enum = CandidateSource.POLICY_OPTIONS

	resolved_surface = surface or ("API" if origin_type == "API" else "Playground")

	if bool(policy) == (decoded_definition is not None):
		_bad_request(_("Provide exactly one of policy or definition."))
	if decoded_definition is not None and not decision_model:
		_bad_request(_("decision_model is required with an ad-hoc definition."))
	if policy_version and not policy:
		_bad_request(_("policy_version requires policy."))

	try:
		return run_for_caller(
			policy=policy,
			definition=decoded_definition,
			decision_model=decision_model,
			state=_json_arg(state),
			candidates=parsed_candidates,
			candidate_source=candidate_source_enum,
			candidate_resolver_id=candidate_resolver_id,
			policy_version=policy_version,
			pinned_deployment=pinned_deployment,
			latency_budget_ms=latency_budget_ms,
			surface=resolved_surface,
			origin_type=origin_type,
			include_raw=_is_admin(),
			idempotency_key=idempotency_key,
			origin_ref=origin_ref,
			agent_run=agent_run,
		)
	except ValueError as exc:
		# Bad caller input (unknown policy/version/model, bad candidate shape): a client
		# error, not a server fault.
		_bad_request(str(exc))


def _bad_request(message: str):
	frappe.local.response["http_status_code"] = 400
	frappe.throw(message, frappe.ValidationError)


def run_for_caller(
	*,
	policy: str | None = None,
	definition: Any = None,
	decision_model: str | None = None,
	state: Any = None,
	candidates: tuple = (),
	candidate_source: CandidateSource | None = None,
	candidate_resolver_id: str | None = None,
	policy_version: str | None = None,
	pinned_deployment: str | None = None,
	latency_budget_ms: int | None = None,
	surface: str,
	origin_type: str,
	include_raw: bool = False,
	idempotency_key: str | None = None,
	origin_ref: str | None = None,
	agent_run: str | None = None,
	api_key: str | None = None,
	stamp_key: bool = True,
) -> dict:
	"""Run one Manual decision as the current user and stamp request provenance.

	Authorization is the caller's job (``run_decision`` for Desk, the REST handlers for
	API keys). The idempotency key is stamped only when ``stamp_key`` is true, so a REST
	handler can withhold it from a call it reports as failed.
	"""
	origin = DecisionOrigin(
		origin_type=origin_type,
		owner_user=frappe.session.user,
		agent_run=agent_run,
	)
	result = service.run_policy(
		policy=policy,
		definition=definition,
		decision_model=decision_model,
		state=state,
		candidates=candidates,
		candidate_source=candidate_source,
		candidate_resolver_id=candidate_resolver_id,
		mode=service.MODE_MANUAL,
		surface=surface,
		origin=origin,
		policy_version=policy_version,
		pinned_deployment=pinned_deployment,
		latency_budget_ms=int(latency_budget_ms) if latency_budget_ms else None,
	)

	if stamp_key:
		stamp_call(
			result.decision_call,
			idempotency_key=idempotency_key,
			origin_ref=origin_ref,
			api_key=api_key,
		)
	return _serialize_service_result(result, include_raw=include_raw)


def find_call_for_key(owner: str, idempotency_key: str, api_key: str | None) -> dict | None:
	"""The call recorded for ``(owner, idempotency_key, api_key)`` with its request hash, or None.

	``api_key`` is part of the identity: a call made through one credential is never visible to
	another credential of the same owner (``None`` matches only session-authenticated calls).
	"""
	rows = frappe.get_all(
		"Decision Call",
		filters={"idempotency_key": idempotency_key, "owner": owner, "api_key": api_key if api_key else ["is", "not set"]},
		fields=["name", "status", "request_hash"],
		order_by="creation asc",
		limit_page_length=1,
	)
	return rows[0] if rows else None


def round_latency(value: Any) -> int | None:
	"""Whole milliseconds, as the API schemas declare (the stored column is a float)."""
	if value is None:
		return None
	try:
		return int(round(float(value)))
	except (TypeError, ValueError):
		return None


def stamp_call(call_name: str | None, **fields: str | None) -> None:
	"""Record request provenance (idempotency key, origin ref, API key) on a Decision Call."""
	values = {key: value for key, value in fields.items() if value}
	if call_name and values:
		frappe.db.set_value("Decision Call", call_name, values, update_modified=False)


def find_replay(owner: str, idempotency_key: str | None, api_key: str | None = None) -> dict | None:
	"""Return the stored result for ``(owner, idempotency_key, api_key)`` or None.

	Uniqueness is enforced here, in code, not by a database index: the identity includes the
	credential (``api_key``; ``None`` matches only session calls), the REST path serializes
	each key under a Redis lock, and a plain ``unique(idempotency_key, owner)`` index would
	forbid the same key on two credentials of one owner and collide on empty keys.
	"""
	if not idempotency_key:
		return None
	row = frappe.db.get_value(
		"Decision Call",
		{"idempotency_key": idempotency_key, "owner": owner, "api_key": api_key if api_key else ["is", "not set"]},
		["name", "status"],
		as_dict=True,
	)
	if not row:
		return None
	return {
		"status": row.status,
		"decision_call": row.name,
		"fallback_action": None,
		"response": None,
		"idempotent_replay": True,
	}


_REPLAY_CALL_FIELDS = (
	"name", "status", "fallback_action", "answer_json", "backend_adapter", "resolved_model",
	"resolved_model_version", "requested_model", "resolved_provider", "resolved_deployment",
	"resolved_provider_model_id", "input_tokens", "output_tokens", "cost", "cost_source",
	"latency_ms", "error_code", "gate_result", "deployment_selection_source",
	"deployment_fallback_chain", "deployment_fallback_count", "origin_ref", "decision_model",
)


def rebuild_response(call_name: str) -> dict:
	"""The run response for a stored ``Decision Call``, in the same shape as a live response.

	Used when an idempotent replay finds the call but not the cached response. Every key a live
	response carries is present; values the row does not keep (model class and family, the
	requested identity, the provider error detail, raw backend metadata, run metadata other than ``origin_ref``) are null.
	"""
	import json

	row = frappe.db.get_value("Decision Call", call_name, list(_REPLAY_CALL_FIELDS), as_dict=True)
	if not row:
		raise frappe.DoesNotExistError(call_name)
	try:
		stored = json.loads(row.answer_json) if row.answer_json else {}
	except ValueError:
		stored = {}
	answers = {}
	for qid, item in (stored.items() if isinstance(stored, dict) else []):
		item = item if isinstance(item, dict) else {"value": item}
		answers[qid] = {
			"question_id": item.get("question_id") or qid,
			"kind": item.get("kind"),
			"value": item.get("value"),
			"probabilities": item.get("probabilities"),
			"confidence": item.get("confidence"),
		}
	try:
		chain = json.loads(row.deployment_fallback_chain) if row.deployment_fallback_chain else []
	except ValueError:
		chain = []
	identity = {
		"model_class": None,
		"model_family": None,
		"canonical_model": row.resolved_model,
		"canonical_version": row.resolved_model_version,
		"provider": row.resolved_provider,
		"deployment": row.resolved_deployment,
		"provider_model_id": row.resolved_provider_model_id,
	}
	status = row.status
	response = {
		"status": status,
		"answers": answers,
		"identity": identity,
		"requested_identity": {k: None for k in identity},
		"backend_adapter": row.backend_adapter,
		"requested_model": row.requested_model,
		"requested_model_version": None,
		"resolved_model": row.resolved_model,
		"resolved_model_version": row.resolved_model_version,
		"usage": {
			"input_tokens": row.input_tokens,
			"output_tokens": row.output_tokens,
			"cost": row.cost,
			"cost_source": row.cost_source,
		},
		"latency_ms": round_latency(row.latency_ms),
		"error_code": row.error_code,
		"error_detail": None,
		"policy_fallback_action": row.fallback_action,
		"gate_result": row.gate_result,
		"deployment_selection_source": row.deployment_selection_source,
		"deployment_fallback_count": row.deployment_fallback_count or 0,
		"deployment_fallback_chain": [str(x) for x in chain] if isinstance(chain, list) else [],
	}
	result = {
		"status": status,
		"decision_call": row.name,
		"fallback_action": row.fallback_action,
		"response": response,
	}
	if row.origin_ref:
		result["metadata"] = {"origin_ref": row.origin_ref}
	return result


def _serialize_service_result(result: "service.ServiceResult", *, include_raw: bool) -> dict:
	from huf.ai.decision.api.read import jsonable

	status = result.status
	return jsonable(
		{
			"status": status.value if hasattr(status, "value") else status,
			"decision_call": result.decision_call,
			"fallback_action": result.fallback_action,
			"response": _serialize_response(result.response, include_raw=include_raw),
		}
	)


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
		"latency_ms": round_latency(response.latency_ms),
		"error_code": response.error_code,
		"error_detail": response.error_detail,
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
