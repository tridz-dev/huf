"""Explicit approval for restoring the revision a Studio page served before a reviewed publish."""

# ruff: noqa: TRY003

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai import action_claims
from huf.ai.deskai import studio_publish_api as publish
from huf.ai.deskai.contracts import VERSION, ContractError, validate_action, validate_context
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

ACTION_KIND = "studio_restore_page"
TARGET_DOCTYPE = "Studio Page"
SOURCE_STATUS = "Applied (unverified)"
# A verified publish can be restored too, but only one an approval mode applied on the user's behalf.
AUTO_SOURCE_STATUS = "Applied"
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_studio_restore" for prefix in ("/api", "/api/v1", "/api/v2")
)


@frappe.whitelist(methods=["POST"])
def propose_studio_restore(payload: Any = None) -> dict[str, Any]:
	"""Create a review of the previous revision against what the page serves now."""
	try:
		_, action = _request(payload, confirming=False)
		generation = _require_restore_policy()
		_, _, review = _review(action, for_update=False)
		approval_id = action_claims.issue_approval(
			publish._bind_review(action, review), policy_generation=generation
		)
	except ContractError as exc:
		frappe.throw(str(exc), frappe.ValidationError)
	return {"version": VERSION, "approval_id": approval_id, **review}


@frappe.whitelist(methods=["POST"])
def confirm_studio_restore(payload: Any = None) -> dict[str, Any]:
	"""Republish the stored previous blocks, then report success only once the served page matches."""
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw(
			"Studio restore confirmation requires its dedicated POST endpoint", frappe.PermissionError
		)

	try:
		data, action = _request(payload, confirming=True)
		generation = _require_restore_policy()
		page, snapshot, review = _review(action, for_update=True)
		action_claims.claim_approval(
			data["approval_id"], publish._bind_review(action, review), policy_generation=generation
		)
		with action_claims.recorded_outcome(data["approval_id"]):
			# Native Studio calls only: save the previous blocks as the draft, then promote it.
			page.save_draft(
				json.dumps(snapshot["previous_blocks"], ensure_ascii=False), review["reviewed_revision"]
			)
			result = page.publish(known_modified=str(page.modified))
			_require_restored(page, review)
			action_claims.mark_undone(review["source_approval_id"], (SOURCE_STATUS, AUTO_SOURCE_STATUS))
			stored_revision = str(page.modified)
			app = frappe.get_doc("Studio App", review["app_name"])
		# Same rule as publishing: the restore is durable before the build and live check run.
		frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
		try:
			build = publish._build_app(app)
			served = publish._verify_served(
				app, page, review, built=build == "built", expected_sha256=review["restore_sha256"]
			)
		except ContractError as exc:
			return _unverified(data["approval_id"], review, stored_revision, result, str(exc), page)
		except Exception as exc:  # noqa: BLE001 - the page is already restored; never surface a 500
			frappe.log_error(title="DeskAI Studio restore verification crashed")
			return _unverified(
				data["approval_id"], review, stored_revision, result, f"verification failed: {exc}", page
			)
	except ContractError as exc:
		frappe.throw(str(exc), frappe.ValidationError)

	return {
		"version": VERSION,
		**review,
		"stored_revision": stored_revision,
		"status": "restored_verified",
		"build": build,
		"served": served,
	}


def _unverified(
	approval_id: str, review: dict[str, Any], stored_revision: str, result: Any, reason: str, page: Any
) -> dict[str, Any]:
	try:
		action_claims.mark_unverified(approval_id, "build_or_verify_failed")
		frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	except Exception:  # noqa: BLE001 - the restore is durable; the report below must still be returned
		frappe.log_error(title="DeskAI Studio restore unverified marker failed")
	return {
		"version": VERSION,
		**review,
		"stored_revision": stored_revision,
		"status": "restored_unverified",
		"live_visibility": "guests" if getattr(page, "allow_guest", 0) else "signed_in_users",
		"verification_error": reason,
		"remediation": (
			"The previous revision is saved as the published page but is not verified live. Open the route "
			"to check it, rebuild the app from Studio, or unpublish the page."
		),
		"unresolved_variants": publish._variants(result),
	}


def _require_restored(page: Any, review: dict[str, Any]) -> None:
	if (
		not page.published
		or page.draft_blocks
		or publish._blocks_digest(page.blocks) != review["restore_sha256"]
	):
		raise ContractError("Studio did not restore the reviewed revision")


def _request(payload: Any, *, confirming: bool) -> tuple[Mapping, dict[str, Any]]:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("Studio restore request must be valid JSON") from exc

	fields = {"version", "context", "action"}
	if confirming:
		fields.add("approval_id")
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("Studio restore request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")

	context = validate_context(payload["context"])
	action = validate_action(payload["action"])
	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if action["kind"] != ACTION_KIND or action["target"]["doctype"] != TARGET_DOCTYPE:
		raise ContractError("unsupported Studio restore action or target")
	if (
		context["doctype"] != TARGET_DOCTYPE
		or context["docname"] != action["target"]["docname"]
		or context["context_id"] != action["context_id"]
		or context["modified"] != action["expected_revision"]
	):
		raise ContractError("Studio restore action does not match the reviewed context")
	args = action["args"]
	if set(args) != {"app_name", "source_approval_id"} or not all(
		isinstance(args[key], str) and args[key].strip() for key in args
	):
		raise ContractError("Studio restore requires exactly an app name and the publish approval id")
	return payload, action


def _require_restore_policy() -> int:
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed_actions = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed_actions, list) or ACTION_KIND not in allowed_actions:
		frappe.throw("DeskAI Studio restore is disabled", frappe.PermissionError)
	return int(settings.policy_generation or 0)


def _snapshot_for(source_id: str, page: Any) -> dict[str, Any]:
	source = action_claims.load_restore_source(source_id)
	if (
		source["action_kind"] != publish.ACTION_KIND
		or source["target_doctype"] != TARGET_DOCTYPE
		or source["target_name"] != page.name
		or source["site"] != frappe.local.site
	):
		raise ContractError("The publish approval does not belong to this page")
	auto_applied = source["status"] == AUTO_SOURCE_STATUS and source.get("approval_source") == "auto_approved"
	if source["status"] != SOURCE_STATUS and not auto_applied:
		if source["status"] == action_claims.UNDONE:
			raise ContractError("This publish was already undone")
		raise ContractError("Only a publish that was not verified, or one applied automatically, can be restored")
	try:
		snapshot = json.loads(source["restore_snapshot"] or "")
		blocks = snapshot["previous_blocks"]
		keys = (snapshot["previous_sha256"], snapshot["published_sha256"], snapshot["published_revision"])
	except (ValueError, KeyError, TypeError) as exc:
		raise ContractError("No previous revision was kept for this publish") from exc
	if (
		snapshot.get("page_name") != page.name
		or not isinstance(blocks, list)
		or not blocks
		or not all(isinstance(key, str) for key in keys)
		or publish._blocks_digest(blocks) != snapshot["previous_sha256"]
	):
		raise ContractError("The stored previous revision is not intact, so it will not be restored")
	return snapshot


def _review(action: dict[str, Any], *, for_update: bool) -> tuple[Any, dict[str, Any], dict[str, Any]]:
	args = action["args"]
	page = frappe.get_doc(TARGET_DOCTYPE, action["target"]["docname"], for_update=for_update)
	if page.studio_app != args["app_name"]:
		frappe.throw("Page does not belong to the requested app", frappe.PermissionError)
	app = frappe.get_doc("Studio App", args["app_name"], for_update=for_update)
	for document in (app, page):
		document.check_permission("read")
		document.check_permission("write")
	if app.is_standard or page.is_standard:
		raise ContractError("Studio restore requires a database-backed app and page")
	for method in ("publish", "save_draft", "reject_if_stale"):
		if not callable(getattr(page, method, None)):
			raise ContractError("installed Studio does not support the native page restore API")
	snapshot = _snapshot_for(args["source_approval_id"], page)
	revision = str(page.modified)
	if action["expected_revision"] != revision:
		frappe.throw("The Studio page changed. Review the current page.", frappe.TimestampMismatchError)
	current = publish._blocks_digest(page.blocks) if page.blocks else ""
	if (
		revision != snapshot["published_revision"]
		or not page.published
		or page.draft_blocks
		or current != snapshot["published_sha256"]
	):
		raise ContractError(
			"The page changed after it was published, so the previous revision will not be restored over newer work"
		)
	return (
		page,
		snapshot,
		{
			"app_name": app.name,
			"page_name": page.name,
			"page_title": page.page_title,
			"app_route": app.route,
			"page_route": page.route,
			"allow_guest": bool(page.allow_guest),
			"reviewed_revision": revision,
			"source_approval_id": args["source_approval_id"],
			"current_sha256": current,
			"restore_sha256": snapshot["previous_sha256"],
		},
	)
