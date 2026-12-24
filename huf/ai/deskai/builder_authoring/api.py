"""Review and approve Builder page drafts and draft edits proposed by DeskAI.

Any user may use these routes with their own Builder Page permission; the service enforces it and never
widens it. An approval is bound to the exact request plus the digest the server computed from it, so a
page that would compile differently at Apply time is refused instead of written.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, NoReturn

import frappe

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.builder_authoring import service
from huf.ai.deskai.builder_authoring.errors import SpecError
from huf.ai.deskai.contracts import (
	VERSION,
	ContractError,
	user_message,
	validate_action,
	validate_context,
)
from huf.ai.deskai.quality.checks import summarize
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

PAGE_KIND = "builder_page_draft_create"
PATCH_KIND = "builder_draft_patch"
TARGET_DOCTYPE = "Builder Page"
NEW_REVISION = "new"
CONFIRM_PAGE = f"{__name__}.confirm_builder_page"
CONFIRM_PATCH = f"{__name__}.confirm_builder_patch"
_PREFIXES = ("/api", "/api/v1", "/api/v2")
CONFIRM_PATHS = frozenset(f"{p}/method/{method}" for p in _PREFIXES for method in (CONFIRM_PAGE, CONFIRM_PATCH))
LABELS = {
	PAGE_KIND: "Creating Builder pages",
	PATCH_KIND: "Editing Builder drafts",
	"builder_publish_page": "Publishing Builder pages",
}

for _kind, _method in ((PAGE_KIND, CONFIRM_PAGE), (PATCH_KIND, CONFIRM_PATCH)):
	if _kind not in action_registry.kinds():
		action_registry.register(_kind, _method, _kind, True)


# --------------------------------------------------------------------------- new page
@frappe.whitelist(methods=["POST"])
def propose_builder_page(payload: Any = None) -> dict[str, Any]:
	"""Compile and check one page spec and issue an approval. Nothing is written to Builder."""
	try:
		_, action = _request(payload, confirming=False, kind=PAGE_KIND, args={"spec"})
		generation = _require_policy(PAGE_KIND)
		review = _review_page(action)
		approval_id = action_claims.issue_approval(_bind_page(action, review), policy_generation=generation)
	except ContractError as exc:
		_refuse(exc)
	return {"version": VERSION, "approval_id": approval_id, **review}


@frappe.whitelist(methods=["POST"])
def confirm_builder_page(payload: Any = None) -> dict[str, Any]:
	"""Claim the reviewed proposal and insert the unpublished page in the same transaction."""
	_require_confirmation_request(CONFIRM_PAGE)
	try:
		data, action = _request(payload, confirming=True, kind=PAGE_KIND, args={"spec"})
		generation = _require_policy(PAGE_KIND)
		review = _review_page(action)
		approval_id = data["approval_id"]
		action_claims.claim_approval(approval_id, _bind_page(action, review), policy_generation=generation)
		with action_claims.recorded_outcome(approval_id):
			created = service.create(action["args"]["spec"])
			_require_digest(created, review["digest"])
	except ContractError as exc:
		_refuse(exc)
	from huf.ai.deskai.quality.render.job import enqueue_result_render

	enqueue_result_render(approval_id, created)
	return {**created, "version": VERSION, "status": "draft_created", "title": review["title"]}


def _review_page(action: Mapping[str, Any]) -> dict[str, Any]:
	frappe.has_permission(TARGET_DOCTYPE, "create", throw=True)
	spec = action["args"]["spec"]
	if not isinstance(spec, Mapping):
		raise ContractError("The page spec must be an object")
	result = service.validate(spec)
	if not result.get("ok"):
		raise SpecError(result.get("errors") or [])
	return {
		"title": str(spec.get("title") or ""),
		"route": str(spec.get("route") or "").strip("/"),
		"archetype": spec.get("archetype"),
		"digest": result["digest"],
		"outline": result.get("outline"),
		"exposure": result.get("exposure"),
		"quality": quality(result.get("findings")),
	}


def _bind_page(action: dict[str, Any], review: Mapping[str, Any]) -> dict[str, Any]:
	return {
		**action,
		"args": {**action["args"], "digest": review["digest"], "exposure": stable_exposure(review["exposure"])},
	}


# --------------------------------------------------------------------------- draft edit
@frappe.whitelist(methods=["POST"])
def propose_builder_patch(payload: Any = None) -> dict[str, Any]:
	"""Dry-run narrow edits against the reviewed revision and issue an approval."""
	try:
		_, action = _request(payload, confirming=False, kind=PATCH_KIND, args={"ops"})
		generation = _require_policy(PATCH_KIND)
		review = _review_patch(action)
		approval_id = action_claims.issue_approval(_bind_patch(action, review), policy_generation=generation)
	except ContractError as exc:
		_refuse(exc)
	return {"version": VERSION, "approval_id": approval_id, **review}


@frappe.whitelist(methods=["POST"])
def confirm_builder_patch(payload: Any = None) -> dict[str, Any]:
	"""Claim the reviewed edits and write them to the draft only."""
	_require_confirmation_request(CONFIRM_PATCH)
	try:
		data, action = _request(payload, confirming=True, kind=PATCH_KIND, args={"ops"})
		generation = _require_policy(PATCH_KIND)
		review = _review_patch(action)
		approval_id = data["approval_id"]
		action_claims.claim_approval(approval_id, _bind_patch(action, review), policy_generation=generation)
		with action_claims.recorded_outcome(approval_id):
			page = action["target"]["docname"]
			result = service.patch(page, action["expected_revision"], action["args"]["ops"])
			_require_digest(result, review["digest"])
	except ContractError as exc:
		_refuse(exc)
	return {
		"version": VERSION,
		"status": "draft_updated",
		"draft_only": True,
		"page": page,
		"title": review["title"],
		"revision": result["revision"],
		"digest": result["digest"],
		"changes": len(result.get("diff") or []),
		"editor_url": editor_route(page),
	}


def _review_patch(action: Mapping[str, Any]) -> dict[str, Any]:
	page = action["target"]["docname"]
	doc = frappe.get_doc(TARGET_DOCTYPE, page)
	doc.check_permission("write")
	ops = action["args"]["ops"]
	if not isinstance(ops, list) or not ops:
		raise ContractError("Supply a non-empty list of edits")
	result = service.patch(page, action["expected_revision"], ops, dry_run=True)
	return {
		"page": page,
		"title": str(doc.page_title or page),
		"route": str(doc.route or ""),
		"live": bool(doc.published),
		"digest": result["digest"],
		"diff": result.get("diff") or [],
		"quality": quality(result.get("findings")),
		# Only there when an edit adds records to the page.
		**{key: result[key] for key in ("exposure", "data_waits_for_publish") if key in result},
	}


def _bind_patch(action: dict[str, Any], review: Mapping[str, Any]) -> dict[str, Any]:
	exposure = stable_exposure(review.get("exposure"))
	return {**action, "args": {**action["args"], "digest": review["digest"], "exposure": exposure}}


# --------------------------------------------------------------------------- shared with publish_api
def quality(findings: Any) -> dict[str, Any]:
	"""Findings in the shape the proposal card reads: check, where, message, fix."""
	rows = [
		{
			"check": f.get("check") or f.get("code") or "",
			"severity": f.get("severity") or "warn",
			"where": f.get("where") or f.get("path") or "",
			"message": f.get("message") or "",
			"fix": f.get("fix") or "",
		}
		for f in findings or []
	]
	return summarize(rows)


def stable_exposure(exposure: Any) -> Any:
	"""What an approval binds: which records and fields become public, not how many match this minute."""
	if not isinstance(exposure, Mapping):
		return exposure
	return {key: value for key, value in exposure.items() if key not in {"matching_records", "text"}}


def editor_route(page: str) -> str:
	"""Path of the Builder editor for one page. The preview needs a query string the card refuses to link."""
	return f"/{str(frappe.conf.get('builder_path') or 'builder').strip('/')}/page/{page}"


def _refuse(exc: ContractError) -> NoReturn:
	stale = getattr(exc, "code", None) in {"stale_revision", "stale_digest"}
	frappe.throw(user_message(exc), frappe.TimestampMismatchError if stale else frappe.ValidationError)
	raise exc  # frappe.throw always raises; this keeps callers honest if it is replaced


def _require_digest(result: Mapping[str, Any], reviewed: str) -> None:
	if result.get("digest") != reviewed:
		raise ContractError("The saved page does not match the reviewed one, so nothing was kept. Review it again")


def _require_confirmation_request(method: str) -> None:
	# Agent tools can reach whitelisted functions from other requests; only the card's own POST may confirm.
	request = getattr(frappe.local, "request", None)
	paths = {f"{prefix}/method/{method}" for prefix in _PREFIXES}
	if request is None or request.method != "POST" or request.path not in paths:
		frappe.throw("Builder confirmation requires its dedicated POST endpoint", frappe.PermissionError)


def _request(
	payload: Any, *, confirming: bool, kind: str, args: set[str], optional: set[str] = frozenset()
) -> tuple[Mapping, dict[str, Any]]:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("Builder request must be valid JSON") from exc
	fields = {"version", "context", "action"} | ({"approval_id"} if confirming else set())
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("Builder request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")
	context = validate_context(payload["context"])
	action = validate_action(payload["action"])
	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if action["kind"] != kind or action["target"]["doctype"] != TARGET_DOCTYPE:
		raise ContractError("unsupported Builder action or target")
	if (
		context["doctype"] != TARGET_DOCTYPE
		or context["docname"] != action["target"]["docname"]
		or context["context_id"] != action["context_id"]
		or context["modified"] != action["expected_revision"]
		or (kind == PAGE_KIND) != (action["expected_revision"] == NEW_REVISION)
	):
		raise ContractError("Builder action does not match the reviewed context")
	if set(action["args"]) - optional != args:
		raise ContractError("Builder action has missing or unrecognized arguments")
	return payload, action


def _require_policy(kind: str) -> int:
	# Serialize against settings writes, even when the singleton has no saved values.
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed, list) or kind not in allowed:
		frappe.throw(
			f"{LABELS[kind]} with DeskAI is not enabled on this site. An administrator can enable it in "
			"Huf DeskAI Settings.",
			frappe.PermissionError,
		)
	return int(settings.policy_generation or 0)
