"""Review and apply a native app blueprint through a dedicated DeskAI approval."""

# ruff: noqa: TRY003

from __future__ import annotations

import json
import time
from collections.abc import Mapping

import frappe

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.contracts import VERSION, ContractError, user_message, validate_action, validate_context
from huf.ai.deskai.quality.checks import check_blueprint, summarize
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

ACTION_KIND = "app_blueprint_create"
TARGET_DOCTYPE = "Workspace"
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_app_blueprint" for prefix in ("/api", "/api/v1", "/api/v2")
)
RENEW_PATHS = frozenset(
	f"{prefix}/method/{__name__}.renew_app_blueprint" for prefix in ("/api", "/api/v1", "/api/v2")
)

action_registry.register(ACTION_KIND, f"{__name__}.confirm_app_blueprint", ACTION_KIND, True)


@frappe.whitelist(methods=["POST"])
def propose_app_blueprint(payload=None):
	"""Validate the blueprint and show exactly what it will create."""
	try:
		_, action = _request(payload, confirming=False)
		generation = _require_policy()
		blueprint = _review(action)
		notes = _review_notes(blueprint, action["args"]["blueprint"])
		approval_id = action_claims.issue_approval(
			{**action, "args": {"blueprint": blueprint}}, policy_generation=generation
		)
		quality = summarize(check_blueprint(blueprint))
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {
		"quality": quality,
		"version": VERSION,
		"approval_id": approval_id,
		"expires_at": action_claims.approval_expires_at(approval_id),
		"blueprint": blueprint,
		"notes": notes,
		"remaining_seconds": action_claims.approval_remaining_seconds(approval_id),
	}


@frappe.whitelist(methods=["POST"])
def renew_app_blueprint(payload=None):
	"""Re-review the same blueprint and renew its approval once, without applying it."""
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in RENEW_PATHS:
		frappe.throw("App approval renewal requires its dedicated endpoint", frappe.PermissionError)
	try:
		data, action = _request(payload, confirming=True)
		generation = _require_policy()
		blueprint = _review(action)
		reviewed_expires_at = data.get("reviewed_expires_at")
		if type(reviewed_expires_at) is not int:
			raise ContractError("approval deadline is missing; review the blueprint again")
		expires_at = action_claims.renew_approval(
			data["approval_id"],
			{**action, "args": {"blueprint": blueprint}},
			policy_generation=generation,
			expected_expires_at=reviewed_expires_at,
		)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {
		"version": VERSION,
		"approval_id": data["approval_id"],
		"expires_at": expires_at,
		"remaining_seconds": max(0, expires_at - int(time.time())),
	}


@frappe.whitelist(methods=["POST"])
def confirm_app_blueprint(payload=None):
	"""Apply the approved blueprint once, using normal Frappe permissions."""
	from huf.ai.deskai.app_builder import apply_blueprint

	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw("App creation requires its dedicated confirmation endpoint", frappe.PermissionError)
	try:
		data, action = _request(payload, confirming=True)
		reviewed_expires_at = data.get("reviewed_expires_at")
		if type(reviewed_expires_at) is not int:
			raise ContractError("approval deadline is missing; review the blueprint again")
		from huf.ai.deskai.app_builder.build_runs import held_lock

		with held_lock("huf-deskai-app-blueprint", timeout=180):
			generation = _require_policy()
			blueprint = _review(action)
			approval_id = data["approval_id"]
			action_claims.claim_approval(
				approval_id,
				{**action, "args": {"blueprint": blueprint}},
				policy_generation=generation,
				expected_expires_at=reviewed_expires_at,
			)
			# Creating a DocType runs DDL. Keep the one-time claim even if Frappe commits schema changes.
			frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
			from huf.ai.deskai.app_builder import build_runs

			if build_runs.is_large(blueprint):
				# Durable path: the claimed approval stays authoritative; stages run in a job.
				with action_claims.recorded_outcome(approval_id):
					build_id = build_runs.start_build(blueprint, approval_id)
				frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
				return {"version": VERSION, "status": "queued", "build_id": build_id, "title": blueprint["title"]}
			with action_claims.recorded_outcome(approval_id):
				result = apply_blueprint(blueprint)
			frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	from huf.ai.deskai.quality.render.job import enqueue_result_render

	enqueue_result_render(approval_id, result)
	return {"version": VERSION, "status": "created", **result}


def _request(payload, *, confirming, kind=ACTION_KIND, target=TARGET_DOCTYPE):
	if frappe.session.user != "Administrator":
		frappe.throw("Only the Administrator can create an app blueprint", frappe.PermissionError)
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("App blueprint request must be valid JSON") from exc
	fields = {"version", "context", "action"}
	if confirming:
		fields.update({"approval_id", "reviewed_expires_at"})
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("App blueprint request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")
	context = validate_context(payload["context"])
	action = validate_action(payload["action"])
	if context["user"] != frappe.session.user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if (
		action["kind"] != kind
		or action["target"]["doctype"] != target
		or context["doctype"] != target
		or context["docname"] != action["target"]["docname"]
		or context["context_id"] != action["context_id"]
		or context["modified"] != "new"
		or action["expected_revision"] != "new"
		or set(action["args"]) not in ({"blueprint"}, {"blueprint", "params"})
		or ("params" in action["args"] and not isinstance(action["args"]["params"], Mapping))
	):
		raise ContractError("App blueprint action does not match the reviewed context")
	return payload, action


_DISABLED_LABELS = {
	"app_blueprint_create": "App blueprint creation",
	"studio_app_draft_create": "Studio app drafts",
}


def _disabled_message(kind):
	label = _DISABLED_LABELS.get(kind) or f"The {kind} action"
	verb = "are" if label.endswith("drafts") else "is"
	return f"{label} {verb} not enabled on this site. An administrator can enable {'them' if verb == 'are' else 'it'} in Huf DeskAI Settings."


def _require_policy(kind=ACTION_KIND):
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	ready = settings.cutover_status == "Suppression Verified" or (
		settings.cutover_status == "Not Required" and not frappe.db.exists("DocType", "DeskAI Settings")
	)
	policy = _settings_payload(settings)
	allowed = policy["allowed_actions"]
	if not ready or not policy["enabled"] or not isinstance(allowed, list) or kind not in allowed:
		frappe.throw(_disabled_message(kind), frappe.PermissionError)
	return int(settings.policy_generation or 0)


def _review(action):
	from huf.ai.deskai.app_builder import validate_blueprint

	blueprint = validate_blueprint(action["args"]["blueprint"])
	if blueprint["title"] != action["target"]["docname"]:
		raise ContractError("App title does not match its reviewed workspace")
	return blueprint


def _review_notes(blueprint, submitted=None):
	"""Plain-language caveats shown before approval; never part of the signed blueprint."""
	from huf.ai.deskai.app_builder import icons

	from huf.ai.deskai.app_builder import home as home_compiler
	from huf.ai.deskai.app_builder.apply import landing_decision

	notes = []
	if blueprint.get("home", {}).get("landing"):
		decision = landing_decision(blueprint["role"], f"/desk/{home_compiler.slug(blueprint['title'])}")
		if decision["status"] == "skipped":
			notes.append(decision["message"])
	if isinstance(submitted, dict):
		notes += icons.icon_change_notes(submitted, blueprint)
	return notes
