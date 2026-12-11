"""Authenticated proposal and confirmation for a single unpublished Studio edit."""

# ruff: noqa: TRY003

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai import action_claims
from huf.ai.deskai.restore import studio_draft
from huf.ai.deskai.contracts import (
	VERSION,
	ContractError,
	user_message,
	validate_action,
	validate_context,
)
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

ACTION_KIND = "studio_draft_text"
TARGET_DOCTYPE = "Studio Page"
ARG_FIELDS = frozenset({"app_name", "section_id", "text_block_id", "text"})
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_studio_draft" for prefix in ("/api", "/api/v1", "/api/v2")
)


@frappe.whitelist(methods=["POST"])
def propose_studio_draft(payload: Any = None) -> dict[str, Any]:
	"""Review one exact edit and issue an approval without writing to Studio."""
	try:
		_, action, edit = _request(payload, confirming=False)
		generation = _require_studio_draft_policy()
		before_text = studio_draft.preview_section_text(edit)
		approval_id = action_claims.issue_approval(action, policy_generation=generation)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {
		"version": VERSION,
		"approval_id": approval_id,
		"before_text": before_text,
		"after_text": edit["text"],
	}


@frappe.whitelist(methods=["POST"])
def confirm_studio_draft(payload: Any = None) -> dict[str, Any]:
	"""Claim a human-reviewed proposal and apply it in the same request transaction."""
	_require_confirmation_request()
	try:
		data, action, edit = _request(payload, confirming=True)
		generation = _require_studio_draft_policy()
		action_claims.claim_approval(data["approval_id"], action, policy_generation=generation)
		with action_claims.recorded_outcome(data["approval_id"]):
			return studio_draft.update_section_text(edit)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)


def _require_confirmation_request() -> None:
	# Custom Function tools can invoke whitelisted methods from other request contexts.
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw("Studio draft confirmation requires its dedicated POST endpoint", frappe.PermissionError)


def _request(payload: Any, *, confirming: bool):
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("Studio action request must be valid JSON") from exc

	fields = {"version", "context", "action"}
	if confirming:
		fields.add("approval_id")
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("Studio action request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")
	context = validate_context(payload["context"])
	action = validate_action(payload["action"])

	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if action["kind"] != ACTION_KIND or action["target"]["doctype"] != TARGET_DOCTYPE:
		raise ContractError("unsupported Studio draft action or target")
	if (
		context["doctype"] != TARGET_DOCTYPE
		or context["docname"] != action["target"]["docname"]
		or context["context_id"] != action["context_id"]
		or context["modified"] != action["expected_revision"]
	):
		raise ContractError("Studio draft action does not match the reviewed context")
	if set(action["args"]) != ARG_FIELDS:
		raise ContractError("Studio draft action has missing or unrecognized arguments")

	edit = {
		"version": VERSION,
		"page_name": action["target"]["docname"],
		"known_modified": action["expected_revision"],
		**action["args"],
	}
	return payload, action, edit


def _require_studio_draft_policy() -> int:
	# Serialize against settings writes, even when the singleton has no saved values.
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed_actions = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed_actions, list) or ACTION_KIND not in allowed_actions:
		frappe.throw("DeskAI Studio draft editing is disabled", frappe.PermissionError)
	return int(settings.policy_generation or 0)
