"""Decision Runtime API: policy validation and publishing."""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe import _

from huf.ai.decision.api.common import _json_arg, require_capability
from huf.ai.decision.errors import DecisionError
from huf.ai.decision.policy import validate_policy_data


@frappe.whitelist()
def validate_policy_definition(definition: Any) -> dict:
	"""Validate an ad-hoc/draft policy definition without saving or running it.

	Requires ``decision.author`` (policy authoring, PLAN.md §3.17). Thin wrapper around
	``huf.ai.decision.policy.validate_policy_data`` -- the same validator ``Decision
	Policy.validate`` and ``run_decision``'s ad-hoc path use, so "valid here" means "will
	be accepted by both save and run".

	Args:
		definition: policy JSON (mapping, or a JSON string) in the
			``validate_policy_data`` shape (``policy_id``, ``questions``, ...).

	Returns:
		On success: ``{"valid": True, "policy_id", "fingerprint", "question_count",
		"question_ids", "required_modalities"}``.
		On failure: ``{"valid": False, "error_code", "message"}`` -- never raises for an
		invalid *definition* (a bad shape is an expected authoring-time result, not a
		server error); still raises ``frappe.PermissionError`` for a missing capability
		and propagates ``TypeError``/``json.JSONDecodeError`` for a malformed argument
		(not a policy-shape problem).
	"""
	require_capability("decision.author")

	data = _json_arg(definition)
	if not isinstance(data, dict):
		frappe.throw(_("definition must be a JSON object"))

	try:
		policy = validate_policy_data(data)
	except DecisionError as exc:
		return {"valid": False, "error_code": exc.code.value, "message": str(exc)}

	return {
		"valid": True,
		"policy_id": policy.policy_id,
		"fingerprint": policy.fingerprint,
		"question_count": len(policy.questions),
		"question_ids": [question.id for question in policy.questions],
		"required_modalities": sorted(policy.required_modalities),
	}


@frappe.whitelist(methods=["POST"])
def publish_policy_version(policy: str, enable: Any = None) -> dict:
	"""Publish a ``Decision Policy``'s current ``definition_json`` as a new version.

	Requires ``decision.admin`` (PLAN.md §5.2 placement table: publish is decision.admin,
	stricter than ``decision.author``'s create/edit-Draft grant). Thin wrapper around the
	existing whitelisted ``Decision Policy.publish_version`` doc method (T2A -- policy.py
	is out of this task's file scope, so publishing logic itself is not duplicated here);
	this function only adds the capability gate and a stable function-style entry point
	for ``decisionApi.ts`` and the public API docs, matching how the other functions in
	this module are called (``huf.ai.decision.api.<name>``, not ``run_doc_method``).

	Args:
		policy: ``Decision Policy`` docname.
		enable: when truthy the policy is also switched on (``enabled = 1``) in the same call,
			so "publish and enable" is one step; when omitted ``enabled`` is left unchanged.

	Returns:
		``{"policy": <docname>, "version": <new Decision Policy Version docname>,
		"enabled": bool}``.
	"""
	require_capability("decision.admin")

	doc = frappe.get_doc("Decision Policy", policy)
	doc.check_permission("write")
	version_name = doc.publish_version()
	if frappe.utils.cint(enable) and not doc.enabled:
		doc.db_set("enabled", 1)

	return {"policy": doc.name, "version": version_name, "enabled": bool(doc.enabled)}


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
	"""Flatten nested JSON into ``{path: leaf}``; lists are indexed (``questions[0].id``)."""
	out: dict[str, Any] = {}
	if isinstance(value, dict):
		if not value and prefix:
			out[prefix] = {}
		for key in sorted(value):
			out.update(_flatten(value[key], f"{prefix}.{key}" if prefix else str(key)))
	elif isinstance(value, list):
		if not value and prefix:
			out[prefix] = []
		for index, item in enumerate(value):
			out.update(_flatten(item, f"{prefix}[{index}]"))
	else:
		out[prefix or "$"] = value
	return out


def diff_definitions(before: Any, after: Any) -> list[dict]:
	"""Leaf-level diff of two policy definitions: ``[{path, before, after}]``.

	A path missing on one side reports ``None`` for that side. Pure function (no I/O).
	"""
	a, b = _flatten(before or {}), _flatten(after or {})
	changes = []
	for path in sorted(set(a) | set(b)):
		if path in a and path in b and a[path] == b[path]:
			continue
		changes.append({"path": path, "before": a.get(path), "after": b.get(path)})
	return changes


def _load_definition(raw: Any) -> Any:
	if not raw:
		return {}
	try:
		return json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		return {}


def _version_rows(policy: str) -> list[dict]:
	return frappe.get_all(
		"Decision Policy Version",
		filters={"policy": policy},
		fields=[
			"name", "version_number", "status", "published_at", "owner",
			"fingerprint",
		],
		order_by="version_number desc",
	)


def _get_policy_for_read(policy: str):
	doc = frappe.get_doc("Decision Policy", policy)
	doc.check_permission("read")
	return doc


@frappe.whitelist()
def list_policy_versions(policy: str) -> dict:
	"""List the published/retired versions of a policy, newest first.

	Requires ``decision.author``. ``is_active`` marks the version runs resolve to by default
	(``Decision Policy.current_version``).
	"""
	require_capability("decision.author")
	doc = _get_policy_for_read(policy)
	active = doc.current_version
	versions = [
		{
			"name": row["name"],
			"version": row["version_number"],
			"status": row["status"],
			"published_on": row["published_at"],
			"published_by": row["owner"],
			"is_active": row["name"] == active,
			"checksum": row["fingerprint"],
		}
		for row in _version_rows(policy)
	]
	return {"policy": doc.name, "active_version": active, "versions": versions}


def _resolve_version(policy: str, ref: Any) -> frappe.model.document.Document:
	"""Resolve a version by docname or by integer version number, within ``policy``."""
	name = str(ref)
	if not frappe.db.exists("Decision Policy Version", {"name": name, "policy": policy}):
		name = frappe.db.get_value(
			"Decision Policy Version",
			{"policy": policy, "version_number": int(ref) if str(ref).isdigit() else -1},
			"name",
		)
	if not name:
		frappe.throw(_("Version {0} not found for policy {1}").format(ref, policy), frappe.DoesNotExistError)
	return frappe.get_doc("Decision Policy Version", name)


@frappe.whitelist()
def diff_policy_versions(policy: str, a: Any, b: Any) -> dict:
	"""Leaf-level definition diff between two versions of one policy (``a`` -> ``b``).

	Requires ``decision.author``. ``a``/``b`` are version docnames or version numbers.
	``b`` may also be the string ``"draft"`` to compare against the unpublished draft.
	"""
	require_capability("decision.author")
	doc = _get_policy_for_read(policy)

	def definition_of(ref: Any):
		if str(ref) == "draft":
			return _load_definition(doc.definition_json)
		return _load_definition(_resolve_version(policy, ref).definition_json)

	return {"policy": doc.name, "a": str(a), "b": str(b), "changes": diff_definitions(definition_of(a), definition_of(b))}


@frappe.whitelist(methods=["POST"])
def set_active_version(policy: str, version: Any) -> dict:
	"""Pin (or roll back) the policy's active version.

	Requires ``decision.admin``. The target must be Published or Retired; it becomes
	Published and any other Published version is retired, so exactly one version is live.
	The draft ``definition_json`` is not touched.
	"""
	require_capability("decision.admin")
	doc = frappe.get_doc("Decision Policy", policy)
	doc.check_permission("write")
	target = _resolve_version(policy, version)
	if target.status not in ("Published", "Retired"):
		frappe.throw(_("Only a published or retired version can be made active."))

	for row in _version_rows(policy):
		if row["name"] != target.name and row["status"] == "Published":
			frappe.db.set_value("Decision Policy Version", row["name"], "status", "Retired")
	if target.status != "Published":
		frappe.db.set_value("Decision Policy Version", target.name, "status", "Published")
	frappe.db.set_value(
		"Decision Policy", doc.name,
		{"current_version": target.name, "fingerprint": target.fingerprint},
	)
	return {"active_version": target.name}


@frappe.whitelist(methods=["POST"])
def set_api_access(policy: str, allow_api_access: Any) -> dict:
	"""Turn external API access for a policy on or off. Requires ``decision.admin``."""
	require_capability("decision.admin")
	doc = frappe.get_doc("Decision Policy", policy)
	doc.check_permission("write")
	value = 1 if frappe.utils.cint(allow_api_access) else 0
	doc.db_set("allow_api_access", value)
	return {"allow_api_access": bool(value)}


# -- Setup wizard & deployment health -------------------------------------------------------
