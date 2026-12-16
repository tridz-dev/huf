"""One-click undo for a Studio draft edit that an approval mode applied on the user's behalf.

A draft edit is reversible, so undoing it needs no approval card. What keeps it safe is a snapshot of
the draft as it was before the edit, kept on the approval record together with the hash of the draft the
edit produced. Undo only runs while the draft still matches that hash; if anyone changed it since, the
route refuses and touches nothing.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
from typing import Any

import frappe

from huf.ai.deskai import action_claims
from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

UNDO_KIND = "studio_draft_undo"
DRAFT_KINDS = frozenset({"studio_draft_patch", "studio_draft_text"})
TARGET_DOCTYPE = "Studio Page"
UNSAFE_MESSAGE = "The draft changed since; undo is no longer safe"
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_draft_undo" for prefix in ("/api", "/api/v1", "/api/v2")
)


def digest(raw: Any) -> str:
	"""Stable hash of a draft; an empty draft hashes to the empty string."""
	if not raw:
		return ""
	blocks = json.loads(raw) if isinstance(raw, str | bytes) else raw
	canonical = json.dumps(blocks, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
	return hashlib.sha256(canonical.encode()).hexdigest()


def _draft_row(page_name: str) -> Any:
	return frappe.db.get_value(TARGET_DOCTYPE, page_name, ["studio_app", "draft_blocks"], as_dict=True)


def capture_before(kind: str, payload: Any) -> dict[str, Any] | None:
	"""The page's draft right now, read before an automatic draft edit. None when undo cannot be offered."""
	if kind not in DRAFT_KINDS:
		return None
	try:
		action = payload["action"]
		page_name = action["target"]["docname"]
		app_name = action["args"]["app_name"]
		row = _draft_row(page_name)
		if not row or row.studio_app != app_name:
			return None
		raw = row.draft_blocks or ""
		return {"page_name": page_name, "app_name": app_name, "previous_draft": raw, "previous_sha256": digest(raw)}
	except Exception:  # noqa: BLE001 - no snapshot means no undo, never a failed apply
		return None


def record_after(approval_id: str, kind: str, before: dict[str, Any], conversation_id: str) -> dict[str, Any] | None:
	"""Keep the snapshot on the approval record and return the undo offer for the notice."""
	try:
		row = _draft_row(before["page_name"])
		if not row or not row.draft_blocks:
			return None
		snapshot = {
			"version": 1,
			"undo": UNDO_KIND,
			"kind": kind,
			"page_name": before["page_name"],
			"app_name": before["app_name"],
			"previous_draft": before["previous_draft"],
			"previous_sha256": before["previous_sha256"],
			"applied_sha256": digest(row.draft_blocks),
			"conversation_id": conversation_id,
		}
		action_claims.save_undo_snapshot(approval_id, json.dumps(snapshot, ensure_ascii=False))
	except Exception:  # noqa: BLE001
		return None
	return {"kind": UNDO_KIND, "source_approval_id": approval_id}


@frappe.whitelist(methods=["POST"])
def confirm_draft_undo(approval_id: str | None = None) -> dict[str, Any]:
	"""Put the draft back as it was before an auto-applied edit, if it is still exactly what that edit left."""
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw("Draft undo requires its dedicated POST endpoint", frappe.PermissionError)
	try:
		return _undo(approval_id, user)
	except ContractError as exc:
		frappe.throw(str(exc), frappe.ValidationError)


def _undo(approval_id: Any, user: str) -> dict[str, Any]:
	source = action_claims.load_restore_source(approval_id)
	if source.get("status") == action_claims.UNDONE:
		raise ContractError("This change was already undone")
	if (
		source.get("status") != "Applied"
		or source.get("approval_source") != "auto_approved"
		or source.get("action_kind") not in DRAFT_KINDS
		or source.get("site") != getattr(frappe.local, "site", None)
	):
		raise ContractError("This change cannot be undone here")
	try:
		snapshot = json.loads(source.get("restore_snapshot") or "")
		page_name, app_name = snapshot["page_name"], snapshot["app_name"]
		previous, previous_sha, applied_sha = snapshot["previous_draft"], snapshot["previous_sha256"], snapshot["applied_sha256"]
		conversation_id = snapshot["conversation_id"]
	except (ValueError, KeyError, TypeError) as exc:
		raise ContractError("No earlier version of this draft was kept") from exc
	if (
		snapshot.get("undo") != UNDO_KIND
		or source.get("target_name") != page_name
		or not isinstance(previous, str)
		or not isinstance(applied_sha, str)
		or digest(previous) != previous_sha
	):
		raise ContractError("The kept earlier version is not intact, so it will not be restored")
	# Only the person who owned the conversation, and made the request, may undo it.
	if source.get("actor") != user or frappe.db.get_value("Agent Conversation", conversation_id, "owner") != user:
		frappe.throw("Only the person who made this change can undo it", frappe.PermissionError)
	_require_policy(snapshot["kind"])

	page = frappe.get_doc(TARGET_DOCTYPE, page_name, for_update=True)
	if page.studio_app != app_name:
		frappe.throw("Page does not belong to the requested app", frappe.PermissionError)
	app = frappe.get_doc("Studio App", app_name)
	for document in (app, page):
		document.check_permission("read")
		document.check_permission("write")
	if app.is_standard or page.is_standard:
		raise ContractError("Studio draft editing requires a database-backed app and page")
	try:
		current = digest(page.draft_blocks)
	except ValueError:
		current = None
	if current != applied_sha:
		raise ContractError(UNSAFE_MESSAGE)

	if previous:
		if not callable(getattr(page, "save_draft", None)):
			raise ContractError("installed Studio does not support the native draft API")
		modified = page.save_draft(previous, known_modified=str(page.modified))
	elif callable(getattr(page, "discard_draft", None)):
		modified = page.discard_draft()
	else:
		frappe.db.set_value(TARGET_DOCTYPE, page_name, "draft_blocks", "")
		modified = None
	action_claims.mark_undone(approval_id, ("Applied",))
	return {
		"version": 1,
		"status": "draft_restored",
		"app_name": app_name,
		"page_name": page_name,
		"known_modified": str(modified) if modified else None,
	}


def _require_policy(kind: str) -> None:
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed, list) or kind not in allowed:
		frappe.throw("DeskAI Studio draft editing is disabled", frappe.PermissionError)
