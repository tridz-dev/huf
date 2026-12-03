"""Decision Runtime API: list/read decision models and calls."""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _

from huf.ai.decision.api.common import _is_admin, _json_arg, require_capability


@frappe.whitelist()
def list_decision_models() -> list[dict]:
	"""List Decision Models for the Playground picker and the Decision tab (PLAN.md §5.3).

	Requires ``decision.run`` (the Playground model picker's own gate, PLAN.md §5.2). A
	caller without ``decision.admin`` only sees ``enabled`` models and gets no deployment
	detail -- deployments (health, provider, pricing) are the Decision tab's job, gated
	``decision.admin`` in the placement table (§5.2 row "Canonical models, deployments,
	failover order, health, Test Connection"). A ``decision.admin`` caller sees every
	model (enabled or not, for management) plus its full deployment chain.

	Returns:
		list of dicts, one per ``Decision Model``:
		``name, model_key, model_name, family, canonical_version, display_name, enabled,
		context_limit, state_limit`` always; ``deployments`` (list of
		``name, deployment_name, provider, provider_model_id, wire_protocol, enabled,
		is_default_for_model, priority, health_status, last_healthcheck,
		latency_budget_ms``, ordered by ``priority``) only for ``decision.admin``.
	"""
	require_capability("decision.run")
	admin = _is_admin()

	filters: dict[str, Any] = {} if admin else {"enabled": 1}
	models = frappe.get_list(
		"Decision Model",
		filters=filters,
		fields=[
			"name", "model_key", "model_name", "family", "canonical_version",
			"display_name", "enabled", "context_limit", "state_limit",
		],
		order_by="model_name asc",
	)

	if not admin:
		return models

	deployments_by_model: dict[str, list[dict]] = {}
	for row in frappe.get_list(
		"Decision Deployment",
		fields=[
			"name", "deployment_name", "decision_model", "provider", "provider_model_id",
			"wire_protocol", "enabled", "is_default_for_model", "priority", "health_status",
			"last_healthcheck", "latency_budget_ms",
		],
		order_by="decision_model asc, priority asc",
	):
		deployments_by_model.setdefault(row.pop("decision_model"), []).append(row)

	for model in models:
		model["deployments"] = deployments_by_model.get(model["name"], [])

	return models


# -- Decision Call read APIs (D5) ------------------------------------------------------------

_DECISION_CALL_LIST_FIELDS = (
	"name", "call_id", "status", "surface", "policy", "policy_version", "mode",
	"origin_type", "decision_model", "resolved_provider", "resolved_deployment",
	"resolved_model", "started_at", "ended_at", "latency_ms", "confidence", "cost",
	"error_code", "agent", "agent_run", "flow_run", "automation", "conversation",
)

_DECISION_CALL_FILTER_FIELDS = frozenset(
	{
		"surface", "policy", "policy_version", "mode", "status", "origin_type",
		"decision_model", "agent", "agent_run", "flow_run", "automation", "conversation",
		"owner_user",
	}
)

# Fields kept out of both list and detail unless the caller holds decision.admin (D5:
# "Raw backend payload and state_snapshot visible only with decision.admin"). answer_json
# is the closest thing to a raw payload that reaches a Decision Call row -- each
# DecisionAnswer (incl. backend_metadata) is persisted into it via `_json_default`'s
# `str(value)` fallback (huf.ai.decision.persistence.persist), so it can carry provider
# diagnostic detail beyond the normalized answer/probabilities/confidence fields below.
_DECISION_CALL_ADMIN_ONLY_FIELDS = ("answer_json", "state_snapshot", "question_snapshot", "state_hash")

_DECISION_CALL_DETAIL_FIELDS = (
	*_DECISION_CALL_LIST_FIELDS,
	"policy_fingerprint", "resolved_provider_model_id", "resolved_model_version",
	"backend_adapter", "flow_node_id", "owner_user", "shadow_of", "candidate_count",
	"candidate_ids_json", "probabilities_json", "input_tokens", "output_tokens",
	"cost_source", "gate_result", "fallback_action", "deployment_selection_source",
	"deployment_fallback_chain", "deployment_fallback_count", "error_message",
)


@frappe.whitelist()
def get_decision_call(name: str) -> dict:
	"""Return one ``Decision Call`` for the Executions detail view (PLAN.md §3.13).

	Visibility is D5 (``huf.huf.doctype.decision_call.decision_call.has_permission``,
	wired via ``hooks.py`` in T2A.14, reused here through ``doc.check_permission`` rather
	than re-implementing the origin-ownership check): ``decision.admin`` or the owner of
	the originating Agent Run / Flow Run / Automation, or the call's own ``owner_user``
	for an origin-less (Playground/API) call.

	Requires ``decision.run`` in addition to the D5 row-level check -- a user who somehow
	owns the origin run but has never been granted ``decision.run`` still should not reach
	Decision Runtime data (mirrors the ``decision.run`` gate on every other read here).

	``answer_json``, ``state_snapshot``, ``question_snapshot`` and ``state_hash`` are
	included only for ``decision.admin`` callers (D5's "raw backend payload and
	state_snapshot" clause -- see ``_DECISION_CALL_ADMIN_ONLY_FIELDS``).
	"""
	require_capability("decision.run")

	doc = frappe.get_doc("Decision Call", name)
	doc.check_permission("read")

	data = {field: doc.get(field) for field in _DECISION_CALL_DETAIL_FIELDS}
	if _is_admin():
		for field in _DECISION_CALL_ADMIN_ONLY_FIELDS:
			data[field] = doc.get(field)
	return data


@frappe.whitelist()
def list_decision_calls(
	filters: Any = None,
	limit_start: int = 0,
	limit_page_length: int = 50,
	order_by: str = "started_at desc",
) -> dict:
	"""List ``Decision Call`` rows for the Executions "Decisions" tab (PLAN.md §3.13).

	Row visibility is D5, enforced by ``frappe.get_list``'s normal permission-query-
	conditions pass (``get_permission_query_conditions`` from
	``huf.huf.doctype.decision_call.decision_call``, wired in ``hooks.py`` by T2A.14) --
	not reimplemented here. Never includes ``answer_json``/``state_snapshot`` (list rows
	only ever carry the normalized summary fields in
	``_DECISION_CALL_LIST_FIELDS``, so there is nothing to admin-gate at list level; detail
	is where D5's raw/state clause applies, via ``get_decision_call``).

	Args:
		filters: mapping (or JSON string) of exact-match filters, restricted to
			``_DECISION_CALL_FILTER_FIELDS`` (surface, policy, policy_version, mode,
			status, origin_type, decision_model, agent, agent_run, flow_run, automation,
			conversation, owner_user).
		limit_start / limit_page_length: pagination; ``limit_page_length`` capped at 200.
		order_by: defaults to newest first.

	Returns:
		``{"rows": [...], "total": int, "limit_start": int, "limit_page_length": int}``.
	"""
	require_capability("decision.run")

	decoded_filters = _json_arg(filters) or {}
	if not isinstance(decoded_filters, dict):
		frappe.throw(_("filters must be a mapping"))
	unknown = set(decoded_filters) - _DECISION_CALL_FILTER_FIELDS
	if unknown:
		frappe.throw(_("Unsupported filter fields: {0}").format(", ".join(sorted(unknown))))

	limit_page_length = min(int(limit_page_length or 50), 200)
	limit_start = max(int(limit_start or 0), 0)

	rows = frappe.get_list(
		"Decision Call",
		filters=decoded_filters,
		fields=list(_DECISION_CALL_LIST_FIELDS),
		order_by=order_by,
		limit_start=limit_start,
		limit_page_length=limit_page_length,
	)
	total = frappe.get_list(
		"Decision Call",
		filters=decoded_filters,
		fields=[{"COUNT": "name", "as": "total"}],
	)[0]["total"]

	return {"rows": rows, "total": total, "limit_start": limit_start, "limit_page_length": limit_page_length}


# -- Policy authoring ---------------------------------------------------------------------
