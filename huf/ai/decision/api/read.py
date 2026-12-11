"""Decision Runtime API: list/read decision models and calls."""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _

from huf.ai.decision.api.common import _is_admin, _json_arg, require_capability
from huf.ai.decision.api.defaults import is_usable_model, resolve_default_deployment
from huf.ai.decision.api.call_rows import fill_list_providers
from huf.ai.decision.api.timefmt import derive_ended_at, normalize_datetimes, to_utc_iso


def jsonable(value: Any) -> Any:
	"""Recursively convert values ``json.dumps`` rejects (datetime, date, time, timedelta,
	Decimal, bytes, sets) to JSON types. Datetimes become ISO-8601 strings in UTC with an
	offset (naive values are site-local wall-clock time, see ``to_utc_iso``)."""
	import datetime as _dt
	import decimal

	if value is None or isinstance(value, (bool, int, str)):
		return value
	if isinstance(value, float):
		return value if value == value and value not in (float("inf"), float("-inf")) else None
	if isinstance(value, _dt.datetime):
		return to_utc_iso(value)
	if isinstance(value, (_dt.date, _dt.time)):
		return value.isoformat()
	if isinstance(value, _dt.timedelta):
		return value.total_seconds()
	if isinstance(value, decimal.Decimal):
		return int(value) if value == value.to_integral_value() else float(value)
	if isinstance(value, (bytes, bytearray)):
		return bytes(value).decode("utf-8", "replace")
	if isinstance(value, dict):
		return {str(k): jsonable(v) for k, v in value.items()}
	if isinstance(value, (list, tuple)):
		return [jsonable(v) for v in value]
	if isinstance(value, (set, frozenset)):
		return sorted((jsonable(v) for v in value), key=str)
	return str(value)


DECISION_CAPABILITIES = ("decision.run", "decision.author", "decision.admin")


def capabilities_for(user: str, runtime_enabled: bool) -> dict:
	"""Pure shape builder for ``get_decision_capabilities`` (kept free of Frappe state for tests)."""
	from huf.permissions import has_capability

	held = {cap: bool(has_capability(user, cap)) for cap in DECISION_CAPABILITIES}
	return {
		"user": user,
		"capabilities": held,
		"can_run": held["decision.run"],
		"can_author": held["decision.author"],
		"can_admin": held["decision.admin"],
		"runtime_enabled": bool(runtime_enabled),
	}


@frappe.whitelist()
def get_decision_capabilities() -> dict:
	"""Return the caller's own decision capabilities and the runtime kill-switch state.

	Deliberately has no ``require_capability`` gate: it only reports what the session user
	already holds (all false for a user with none), so the UI can render a denied state.
	"""
	enabled = frappe.db.get_single_value("Agent Settings", "decision_runtime_enabled")
	return capabilities_for(frappe.session.user, bool(enabled))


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

	for model in models:
		# A blank display name must never reach a picker as an empty option.
		model["display_name"] = (model.get("display_name") or "").strip() or model.get("model_name") or model["name"]

	if not admin:
		return jsonable(models)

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
		model["usable"] = is_usable_model(model)
		model["default_deployment"] = resolve_default_deployment(model["deployments"]) if model["enabled"] else None
	models.sort(key=lambda m: not m["usable"])  # usable-first: a picker preselecting row 0 gets a model that can answer
	return jsonable(models)


_POLICY_SUMMARY_FIELDS = (
	"name", "policy_name", "purpose", "default_model", "current_version", "enabled", "modified",
	"description",
)


def build_policy_summaries(
	policies: list[dict],
	versions: list[dict],
	binding_rows: list[dict],
	flow_refs: dict[str, int],
) -> list[dict]:
	"""Pure shape builder for ``list_policy_summaries`` (no Frappe state, unit-testable).

	``status``/``version_number`` describe the live version: the Published one when present,
	otherwise the newest version, otherwise ``Draft`` with no number.
	"""
	by_policy: dict[str, list[dict]] = {}
	for version in versions:
		by_policy.setdefault(version["policy"], []).append(version)

	agents_by_policy: dict[str, set[str]] = {}
	for row in binding_rows:
		agents_by_policy.setdefault(row["policy"], set()).add(row["parent"])

	out = []
	for policy in policies:
		rows = sorted(by_policy.get(policy["name"], []), key=lambda r: r["version_number"], reverse=True)
		live = next((r for r in rows if r["status"] == "Published"), rows[0] if rows else None)
		out.append(
			{
				**policy,
				"status": live["status"] if live else "Draft",
				"version_number": live["version_number"] if live else None,
				"agent_count": len(agents_by_policy.get(policy["name"], ())),
				"flow_count": flow_refs.get(policy["name"], 0),
			}
		)
	return out


@frappe.whitelist()
def list_policy_summaries() -> list[dict]:
	"""Policy list rows for the Decision Policies page, with live version, status and usage.

	Requires ``decision.run``. Row visibility follows ``frappe.get_list`` on ``Decision Policy``
	(the caller's own DocType permissions); versions, agent bindings and flow references are
	then read server-side for exactly those policies only, so a caller never needs direct
	permission on the child ``Agent Decision Binding`` table or ``Decision Policy Version``.

	Returns a list of ``name, policy_name, purpose, default_model, current_version, enabled,
	modified, description, status, version_number, agent_count, flow_count``, newest first.
	"""
	require_capability("decision.run")

	policies = frappe.get_list(
		"Decision Policy",
		fields=list(_POLICY_SUMMARY_FIELDS),
		order_by="modified desc",
		limit_page_length=500,
	)
	names = [p["name"] for p in policies]
	if not names:
		return []

	versions = frappe.get_all(
		"Decision Policy Version",
		filters={"policy": ["in", names]},
		fields=["policy", "status", "version_number"],
		limit_page_length=0,
	)
	binding_rows = frappe.get_all(
		"Agent Decision Binding",
		filters={"policy": ["in", names], "parenttype": "Agent"},
		fields=["policy", "parent"],
		limit_page_length=0,
	)

	from huf.ai.decision.ops.policy_references import get_policy_references

	flow_refs = {name: len({ref["flow_id"] for ref in get_policy_references(name)}) for name in names}
	return jsonable(build_policy_summaries(policies, versions, binding_rows, flow_refs))


_MODEL_EDITABLE_FIELDS = frozenset(
	{"display_name", "enabled", "context_limit", "state_limit", "capabilities_json", "metadata_json"}
)
_DEPLOYMENT_EDITABLE_FIELDS = frozenset(
	{
		"deployment_name", "wire_protocol", "endpoint_path", "adapter_override", "latency_budget_ms", "enabled",
		"is_default_for_model", "priority", "supports_select", "supports_judge", "supports_score",
		"supports_parallel_questions", "supports_probabilities", "supports_confidence",
		"input_modalities", "context_limit_override", "state_limit_override", "pricing_override",
		"input_price_per_million", "output_price_per_million", "provider_rate_limits_json",
		"provider_metadata_json",
	}
)


def _save_admin_doc(doctype: str, name: str, values: Any, allowed: frozenset[str]) -> dict:
	require_capability("decision.admin")
	data = _json_arg(values) or {}
	if not isinstance(data, dict):
		frappe.throw(_("values must be a mapping"))
	unknown = set(data) - allowed
	if unknown:
		frappe.throw(_("Fields cannot be changed here: {0}").format(", ".join(sorted(unknown))))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	doc.update(data)
	doc.save()
	return {"name": doc.name}


@frappe.whitelist(methods=["POST"])
def save_decision_model(name: str, values: Any) -> dict:
	"""Edit a Decision Model. Requires ``decision.admin`` (checked here, not only by Desk roles)."""
	require_capability("decision.admin")
	return _save_admin_doc("Decision Model", name, values, _MODEL_EDITABLE_FIELDS)


@frappe.whitelist(methods=["POST"])
def save_decision_deployment(name: str, values: Any) -> dict:
	"""Edit a Decision Deployment. Requires ``decision.admin``; provider and model id are fixed."""
	require_capability("decision.admin")
	return _save_admin_doc("Decision Deployment", name, values, _DEPLOYMENT_EDITABLE_FIELDS)


# -- Decision Call read APIs (D5) ------------------------------------------------------------

_DECISION_CALL_LIST_FIELDS = (
	"name", "call_id", "status", "surface", "policy", "policy_version", "mode",
	"origin_type", "decision_model", "resolved_provider", "resolved_deployment",
	"resolved_model", "started_at", "ended_at", "latency_ms", "confidence", "cost", "creation",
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


def _stored_answers(raw: Any) -> list[dict]:
	"""Normalized answers (no backend metadata) parsed from a stored ``answer_json``."""
	import json

	try:
		parsed = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		return []
	if not isinstance(parsed, dict):
		return []
	answers = []
	for qid, item in parsed.items():
		if not isinstance(item, dict):
			# Rows persisted before answers were stored whole keep only each answer's bare value
			# (no kind, probabilities or confidence); the confidence is then unknown, not zero.
			item = {"value": item}
		answers.append(
			{
				"question_id": item.get("question_id") or qid,
				"kind": item.get("kind"),
				"value": item.get("value"),
				"probabilities": item.get("probabilities"),
				"confidence": item.get("confidence"),
			}
		)
	return answers


def _stored_answers_chain(raw: Any) -> list[str]:
	import json

	try:
		parsed = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		return []
	return [str(x) for x in parsed] if isinstance(parsed, list) else []


def _fill_provenance(data: dict, doc: Any) -> None:
	"""Fill deployment, provider, model id and start time that older rows left empty.

	The deployment comes from the recorded failover chain; provider and provider model id from
	that deployment; ``started_at`` from the row's creation time.
	"""
	if not data.get("resolved_deployment"):
		chain = _stored_answers_chain(doc.get("deployment_fallback_chain"))
		data["resolved_deployment"] = chain[0] if chain else None
	deployment = data.get("resolved_deployment")
	if deployment and (not data.get("resolved_provider") or not data.get("resolved_provider_model_id")):
		found = frappe.db.get_value("Decision Deployment", deployment, ["provider", "provider_model_id"], as_dict=True)
		if found:
			data["resolved_provider"] = data.get("resolved_provider") or found.provider
			data["resolved_provider_model_id"] = data.get("resolved_provider_model_id") or found.provider_model_id
	if not data.get("started_at"):
		data["started_at"] = doc.get("creation")


def _distribution(stored: Any, answers: list[dict]) -> dict | None:
	"""The probability distribution to show: the stored one, else the answers' own.

	One question yields ``{option: p}``; several yield ``{question_id: {option: p}}``.
	"""
	import json

	try:
		parsed = json.loads(stored) if isinstance(stored, str) and stored.strip() else stored
	except ValueError:
		parsed = None
	if isinstance(parsed, dict) and parsed:
		return parsed
	found = {a["question_id"]: a["probabilities"] for a in answers if isinstance(a.get("probabilities"), dict) and a["probabilities"]}
	if not found:
		return None
	return next(iter(found.values())) if len(found) == 1 else found


def _reported_confidence(answers: list[dict]) -> float | None:
	"""Lowest confidence the model reported across answers; None when it reported none.

	The ``confidence`` column defaults to 0 when nothing was reported, which reads as "0%
	sure". Absent confidence is therefore None here, never 0.
	"""
	values = [a["confidence"] for a in answers if isinstance(a.get("confidence"), (int, float))]
	return min(values) if values else None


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
	answers = _stored_answers(doc.get("answer_json"))
	data["answers"] = answers
	data["confidence"] = _reported_confidence(answers)
	_fill_provenance(data, doc)
	data["ended_at"] = derive_ended_at(data.get("started_at"), data.get("latency_ms"), data.get("ended_at"))
	normalize_datetimes(data)
	data["probabilities_json"] = _distribution(data.get("probabilities_json"), answers)
	if _is_admin():
		for field in _DECISION_CALL_ADMIN_ONLY_FIELDS:
			data[field] = doc.get(field)
	return jsonable(data)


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

	if rows:
		extra = {
			r["name"]: r
			for r in frappe.get_all(
				"Decision Call",
				filters={"name": ["in", [r["name"] for r in rows]]},
				fields=["name", "answer_json", "deployment_fallback_chain"],
			)
		}
		for row in rows:
			row["confidence"] = _reported_confidence(_stored_answers(extra.get(row["name"], {}).get("answer_json")))
			row["started_at"] = row.get("started_at") or row.get("creation")
			if not row.get("resolved_deployment"):
				chain = _stored_answers_chain(extra.get(row["name"], {}).get("deployment_fallback_chain"))
				row["resolved_deployment"] = chain[0] if chain else None
		fill_list_providers(rows)
		for row in rows:
			row["ended_at"] = derive_ended_at(row.get("started_at"), row.get("latency_ms"), row.get("ended_at"))
			normalize_datetimes(row)

	return jsonable(
		{"rows": rows, "total": total, "limit_start": limit_start, "limit_page_length": limit_page_length}
	)


# -- Policy authoring ---------------------------------------------------------------------
