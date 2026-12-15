"""Explicit approval for promoting one reviewed Studio page draft."""

# ruff: noqa: TRY003

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Mapping
from typing import Any

import frappe
import requests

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

ACTION_KIND = "studio_publish_page"
TARGET_DOCTYPE = "Studio Page"
VERIFY_TIMEOUT = 20
BUNDLE_SRC = re.compile(r'<script[^>]+src="(/(?:files|assets)/[^"]+\.js)"')
CONFIRM_PATHS = frozenset(
	f"{prefix}/method/{__name__}.confirm_studio_publish" for prefix in ("/api", "/api/v1", "/api/v2")
)


@frappe.whitelist(methods=["POST"])
def propose_studio_publish(payload: Any = None) -> dict[str, Any]:
	"""Create a review for the current persisted draft and its destination."""
	try:
		_, action = _request(payload, confirming=False)
		generation = _require_publish_policy()
		_, review = _review(action, for_update=False)
		approval_id = action_claims.issue_approval(_bind_review(action, review), policy_generation=generation)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)
	return {"version": VERSION, "approval_id": approval_id, **review}


@frappe.whitelist(methods=["POST"])
def confirm_studio_publish(payload: Any = None) -> dict[str, Any]:
	"""Promote the reviewed draft, build, and report success only once the served page matches it."""
	request = getattr(frappe.local, "request", None)
	if request is None or request.method != "POST" or request.path not in CONFIRM_PATHS:
		frappe.throw(
			"Studio publish confirmation requires its dedicated POST endpoint", frappe.PermissionError
		)

	try:
		data, action = _request(payload, confirming=True)
		generation = _require_publish_policy()
		page, review = _review(action, for_update=True)
		action_claims.claim_approval(
			data["approval_id"], _bind_review(action, review), policy_generation=generation
		)
		previous = _previous_published(page)  # captured before promotion replaces the blocks
		with action_claims.recorded_outcome(data["approval_id"]):
			result = page.publish(known_modified=review["reviewed_revision"])
			_require_promoted(page, review)
			stored_revision = str(page.modified)
			restore = _keep_restore_point(data["approval_id"], review, previous, stored_revision)
			app = frappe.get_doc("Studio App", review["app_name"])
		# The build and the live-route check run in other processes, so the promotion and the
		# Applied outcome must be durable first. From here the page IS published: a failure below
		# is reported as published-but-unverified and must never roll the outcome back or mark it Failed.
		frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
		try:
			build = _build_app(app)
			served = _verify_with_retry(app, page, review, built=build == "built")
		except ContractError as exc:
			return _unverified(
				data["approval_id"], review, stored_revision, result, user_message(exc), page, restore
			)
		except Exception as exc:  # noqa: BLE001 - the page is already live; never surface a 500
			frappe.log_error(title="DeskAI Studio publish verification crashed")
			return _unverified(
				data["approval_id"],
				review,
				stored_revision,
				result,
				f"verification failed: {exc}",
				page,
				restore,
			)
	except ContractError as exc:
		frappe.throw(user_message(exc), frappe.ValidationError)

	return {
		"version": VERSION,
		**review,
		"stored_revision": stored_revision,
		"status": "published_verified",
		"build": build,
		"served": served,
		"unresolved_variants": result["unresolved_variants"],
	}


def _variants(result: Any) -> Any:
	try:
		return result["unresolved_variants"]
	except Exception:  # noqa: BLE001 - reporting a live page must not depend on this field
		return []


def _unverified(
	approval_id: str,
	review: dict[str, Any],
	stored_revision: str,
	result: Any,
	reason: str,
	page: Any,
	restore: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
	"""Report a committed publish whose build or live check failed; the page may already be served."""
	try:
		action_claims.mark_unverified(approval_id, "build_or_verify_failed")
		frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	except Exception:  # noqa: BLE001 - the page is live; the report below must still be returned
		frappe.log_error(title="DeskAI Studio publish unverified marker failed")
	return {
		"version": VERSION,
		**review,
		"stored_revision": stored_revision,
		"status": "published_unverified",
		"live_visibility": "guests" if getattr(page, "allow_guest", 0) else "signed_in_users",
		"verification_error": reason,
		"remediation": (
			"The page is published in the database and may already be live. Open the route to check it, "
			"then rebuild the app from Studio, restore the previous revision, or unpublish the page "
			"if it is wrong."
		),
		"restore": dict(restore or {"available": False, "reason": "no restore point was kept"}),
		"unresolved_variants": _variants(result),
	}


def _previous_published(page: Any) -> dict[str, Any]:
	"""The blocks the page serves right now, read before the draft replaces them."""
	try:
		blocks = studio_draft._decode_blocks(page.blocks) if page.published and page.blocks else []
	except ContractError:
		blocks = []
	return {"published": bool(page.published), "blocks": blocks}


def _keep_restore_point(
	approval_id: str, review: dict[str, Any], previous: dict[str, Any], stored_revision: str
) -> dict[str, Any]:
	"""Store the previously published blocks on the approval, in the promoting transaction."""
	blocks = previous["blocks"]
	if not previous["published"] or not blocks:
		return {
			"available": False,
			"reason": "the page had no published revision before this publish, so there is nothing to restore",
		}
	snapshot = {
		"version": 1,
		"app_name": review["app_name"],
		"page_name": review["page_name"],
		"previous_blocks": blocks,
		"previous_sha256": _blocks_digest(blocks),
		"published_sha256": review["draft_sha256"],
		"published_revision": stored_revision,
	}
	action_claims.save_restore_snapshot(approval_id, json.dumps(snapshot, ensure_ascii=False))
	return {"available": True, "source_approval_id": approval_id, "published_revision": stored_revision}


def _can_build_bundle() -> bool:
	from frappe.studio.build import can_build_bundle

	return can_build_bundle()


def _require_promoted(page: Any, review: dict[str, Any]) -> None:
	if not page.published or page.draft_blocks or _blocks_digest(page.blocks) != review["draft_sha256"]:
		raise ContractError("Studio did not promote the reviewed draft")


BUILD_ATTEMPTS = 3
BUILD_BACKOFF_SECONDS = 5
_KILLED_MARKERS = ("exit code 143", "exit code 137", "terminated", "killed", "sigterm", "sigkill", "heap out of memory")


def _was_killed(exc: BaseException) -> bool:
	"""A build the host killed (earlyoom or the kernel OOM killer sends SIGTERM/SIGKILL) is transient."""
	text = f"{exc} {getattr(exc, 'output', '')}".lower()
	return any(marker in text for marker in _KILLED_MARKERS)


def _build_app(app: Any) -> str:
	if not _can_build_bundle():
		return "not_required"  # database apps are served by the browser renderer without a bundle
	last: Exception | None = None
	for attempt in range(1, BUILD_ATTEMPTS + 1):
		try:
			app.build_app_bundle()
			return "built"
		except Exception as exc:
			last = exc
			if not _was_killed(exc) or attempt == BUILD_ATTEMPTS:
				break
			time.sleep(BUILD_BACKOFF_SECONDS * attempt)
	frappe.log_error(title=f"DeskAI Studio publish build failed: {app.name}")
	if _was_killed(last):
		raise ContractError(
			"The page is published in the database but the app build was killed by the host "
			f"(out of memory) on all {BUILD_ATTEMPTS} attempts, so it is not verified live"
		) from last
	raise ContractError(
		"The page is published in the database but the app build failed, so it is not verified live"
	) from last


def _verify_with_retry(app: Any, page: Any, review: dict[str, Any], *, built: bool) -> dict[str, Any]:
	"""The server that must answer may itself have been restarted by the host after a kill: retry a
	transport failure or 5xx a few times with backoff; a content mismatch is final."""
	for attempt in range(1, BUILD_ATTEMPTS + 1):
		try:
			return _verify_served(app, page, review, built=built)
		except ContractError as exc:
			transient = any(t in str(exc) for t in ("Error)", "Timeout)", "route 5", "returned 5"))
			if not transient or attempt == BUILD_ATTEMPTS:
				raise
			time.sleep(BUILD_BACKOFF_SECONDS * attempt)
	raise AssertionError("unreachable")


def _verify_served(
	app: Any, page: Any, review: dict[str, Any], *, built: bool, expected_sha256: str | None = None
) -> dict[str, Any]:
	"""Fetch the live site over HTTP and require the reviewed blocks and route to be served."""
	expected = expected_sha256 or review["draft_sha256"]
	request = getattr(frappe.local, "request", None)
	base = (
		frappe.conf.get("deskai_verify_base_url")
		or getattr(request, "host_url", None)
		or frappe.utils.get_url()
	).rstrip("/")
	cookies = {}
	if not page.allow_guest:
		sid = (getattr(request, "cookies", None) or {}).get("sid")
		cookies = {"sid": sid} if sid else {}
	failure = "The page is published in the database but the live route could not be verified"
	try:
		api = requests.get(
			f"{base}/api/method/frappe.studio.doctype.studio_page.studio_page.get_page",
			params={"app_name": app.name, "page_name": page.name},
			cookies=cookies,
			allow_redirects=False,
			timeout=VERIFY_TIMEOUT,
		)
		route = requests.get(
			f"{base}/{app.route}{page.route if page.route != '/' else '/'}",
			cookies=cookies,
			allow_redirects=False,
			timeout=VERIFY_TIMEOUT,
		)
		served_blocks = api.json()["message"]["blocks"] if api.status_code == 200 else None
	except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
		raise ContractError(f"{failure} ({type(exc).__name__})") from exc
	if route.status_code != 200 or served_blocks is None:
		raise ContractError(f"{failure} (route {route.status_code}, page data {api.status_code})")
	if _blocks_digest(served_blocks) != expected:
		raise ContractError(f"{failure}: the served page does not contain the reviewed revision")
	assets = _verify_bundle(base, route.text, cookies, failure) if built else []
	return {
		"route": f"/{app.route}{page.route}",
		"route_status": 200,
		"served_sha256": expected,
		"bundle_assets": assets,
	}


def _verify_bundle(base: str, html: str, cookies: dict[str, str], failure: str) -> list[str]:
	"""A built app must serve the bundle its route page loads, not only the page markup."""
	paths = BUNDLE_SRC.findall(html or "")
	if not paths:
		raise ContractError(f"{failure}: the route page does not load a built bundle")
	for path in paths:
		try:
			response = requests.get(
				f"{base}{path}", cookies=cookies, allow_redirects=False, timeout=VERIFY_TIMEOUT
			)
		except requests.RequestException as exc:
			raise ContractError(f"{failure} ({type(exc).__name__})") from exc
		if response.status_code != 200:
			raise ContractError(f"{failure}: bundle {path} returned {response.status_code}")
	return paths


def _request(payload: Any, *, confirming: bool) -> tuple[Mapping, dict[str, Any]]:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except json.JSONDecodeError as exc:
			raise ContractError("Studio publish request must be valid JSON") from exc

	fields = {"version", "context", "action"}
	if confirming:
		fields.add("approval_id")
	if not isinstance(payload, Mapping) or set(payload) != fields:
		raise ContractError("Studio publish request has missing or unrecognized fields")
	if type(payload["version"]) is not int or payload["version"] != VERSION:
		raise ContractError("unsupported contract version")

	context = validate_context(payload["context"])
	action = validate_action(payload["action"])
	if context["user"] != user or context["site"] != frappe.local.site:
		frappe.throw("DeskAI context does not match the current session", frappe.PermissionError)
	if action["kind"] != ACTION_KIND or action["target"]["doctype"] != TARGET_DOCTYPE:
		raise ContractError("unsupported Studio publish action or target")
	if (
		context["doctype"] != TARGET_DOCTYPE
		or context["docname"] != action["target"]["docname"]
		or context["context_id"] != action["context_id"]
		or context["modified"] != action["expected_revision"]
	):
		raise ContractError("Studio publish action does not match the reviewed context")
	args = action["args"]
	if set(args) != {"app_name"} or not isinstance(args["app_name"], str) or not args["app_name"].strip():
		raise ContractError("Studio publish requires exactly one app name")
	return payload, action


def _require_publish_policy() -> int:
	frappe.db.get_value("DocType", SETTINGS_DOCTYPE, "name", for_update=True)
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE, for_update=True)
	if settings.cutover_status != "Suppression Verified" and (
		settings.cutover_status != "Not Required" or frappe.db.exists("DocType", "DeskAI Settings")
	):
		frappe.throw("DeskAI legacy launcher cutover is not verified", frappe.ValidationError)
	policy = _settings_payload(settings)
	allowed_actions = policy["allowed_actions"]
	if not policy["enabled"] or not isinstance(allowed_actions, list) or ACTION_KIND not in allowed_actions:
		frappe.throw("DeskAI Studio publishing is disabled", frappe.PermissionError)
	return int(settings.policy_generation or 0)


def _review(action: dict[str, Any], *, for_update: bool) -> tuple[Any, dict[str, Any]]:
	app_name = action["args"]["app_name"]
	page = frappe.get_doc(TARGET_DOCTYPE, action["target"]["docname"], for_update=for_update)
	if page.studio_app != app_name:
		frappe.throw("Page does not belong to the requested app", frappe.PermissionError)
	app = frappe.get_doc("Studio App", app_name, for_update=for_update)
	for document in (app, page):
		document.check_permission("read")
		document.check_permission("write")
	if app.is_standard or page.is_standard:
		raise ContractError("Studio publishing requires a database-backed app and page")
	if not callable(getattr(page, "publish", None)) or not callable(getattr(page, "reject_if_stale", None)):
		raise ContractError("installed Studio does not support the native page publish API")
	revision = str(page.modified)
	if action["expected_revision"] != revision:
		frappe.throw("The Studio page changed. Review the current draft.", frappe.TimestampMismatchError)
	if not page.draft_blocks:
		raise ContractError("Studio publishing requires a saved draft with blocks")
	blocks = studio_draft._decode_blocks(page.draft_blocks)
	if not blocks:
		raise ContractError("Studio publishing requires a saved draft with blocks")
	return page, {
		"app_name": app.name,
		"page_name": page.name,
		"page_title": page.page_title,
		"app_route": app.route,
		"page_route": page.route,
		"allow_guest": bool(page.allow_guest),
		"reviewed_revision": revision,
		"draft_sha256": _blocks_digest(blocks),
	}


def _bind_review(action: dict[str, Any], review: dict[str, Any]) -> dict[str, Any]:
	# Bind the server-read destination and draft content alongside the user's action.
	return {**action, "args": review}


def _blocks_digest(value: Any) -> str:
	blocks = studio_draft._decode_blocks(value)
	canonical = json.dumps(blocks, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
	return hashlib.sha256(canonical.encode()).hexdigest()
