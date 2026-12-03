"""Decision Runtime API: policy validation and publishing."""

from __future__ import annotations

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


@frappe.whitelist()
def publish_policy_version(policy: str) -> dict:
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

	Returns:
		``{"policy": <docname>, "version": <new Decision Policy Version docname>}``.
	"""
	require_capability("decision.admin")

	doc = frappe.get_doc("Decision Policy", policy)
	doc.check_permission("write")
	version_name = doc.publish_version()

	return {"policy": doc.name, "version": version_name}


# -- Setup wizard & deployment health -------------------------------------------------------
