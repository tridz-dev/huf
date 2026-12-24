"""Explicit approval for making one reviewed Builder draft live.

The card shows who can see the page, which records it exposes and whether it becomes the home page.
All three are part of the approval, so any change to them after the review is refused.
"""

# ruff: noqa: TRY003

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.builder_authoring import service
from huf.ai.deskai.builder_authoring.api import (
	TARGET_DOCTYPE,
	_refuse,
	_request,
	_require_confirmation_request,
	_require_policy,
	editor_route,
	stable_exposure,
)
from huf.ai.deskai.contracts import VERSION, ContractError

ACTION_KIND = "builder_publish_page"
CONFIRM_METHOD = f"{__name__}.confirm_builder_publish"
CONFIRM_PATHS = frozenset(f"{prefix}/method/{CONFIRM_METHOD}" for prefix in ("/api", "/api/v1", "/api/v2"))
REVIEWED = ("page", "title", "route", "digest", "revision", "exposure", "guest_visible", "becomes_home", "replaces_home")
OPTIONAL = ("replaces_live", "custom_code", "provenance")  # told to the reviewer when the engine knows them

if ACTION_KIND not in action_registry.kinds():
	action_registry.register(ACTION_KIND, CONFIRM_METHOD, ACTION_KIND, True)


@frappe.whitelist(methods=["POST"])
def propose_builder_publish(payload: Any = None) -> dict[str, Any]:
	"""Review the saved draft and what publishing it exposes. Nothing goes live."""
	try:
		_, action = _publish_request(payload, confirming=False)
		generation = _require_policy(ACTION_KIND)
		review = _review(action)
		approval_id = action_claims.issue_approval(_bind(action, review), policy_generation=generation)
	except ContractError as exc:
		_refuse(exc)
	return {"version": VERSION, "approval_id": approval_id, **review}


@frappe.whitelist(methods=["POST"])
def confirm_builder_publish(payload: Any = None) -> dict[str, Any]:
	"""Publish the reviewed draft, then render it once and say whether that worked."""
	_require_confirmation_request(CONFIRM_METHOD)
	try:
		data, action = _publish_request(payload, confirming=True)
		generation = _require_policy(ACTION_KIND)
		review = _review(action)
		approval_id = data["approval_id"]
		action_claims.claim_approval(approval_id, _bind(action, review), policy_generation=generation)
		with action_claims.recorded_outcome(approval_id):
			result = service.publish(review["page"], review["revision"], review["digest"], **action["args"])
			if not result.get("published"):
				raise ContractError("Builder did not publish the reviewed draft")
	except ContractError as exc:
		_refuse(exc)
	# The page is live from here on: a failing check is reported, never rolled back or marked Failed.
	frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	problem = _verify(review["page"])
	if problem:
		action_claims.mark_unverified(approval_id, "render_check_failed")
	return {
		"version": VERSION,
		**review,
		"status": "published_unverified" if problem else "published_verified",
		"route": result.get("route") or review["route"],
		"revision": result.get("revision") or review["revision"],
		"url": result.get("url"),
		"editor_url": editor_route(review["page"]),
		"verification_error": problem,
	}


def _publish_request(payload: Any, *, confirming: bool) -> tuple[Mapping, dict[str, Any]]:
	"""The one argument is ``home: true``: also make the page the site's home page."""
	data, action = _request(payload, confirming=confirming, kind=ACTION_KIND, args=set(), optional={"home"})
	if action["args"].get("home", True) is not True:
		raise ContractError("home must be true or left out")
	return data, action


def _review(action: Mapping[str, Any]) -> dict[str, Any]:
	page = action["target"]["docname"]
	frappe.get_doc(TARGET_DOCTYPE, page).check_permission("write")
	review = service.publish_review(page, action["expected_revision"], **action["args"])
	return {key: review.get(key) for key in REVIEWED} | {key: review[key] for key in OPTIONAL if key in review}


def _bind(action: dict[str, Any], review: Mapping[str, Any]) -> dict[str, Any]:
	return {**action, "args": {**review, "exposure": stable_exposure(review["exposure"])}}


def _verify(page: str) -> str | None:
	"""Why the published page could not be confirmed, or None when it renders."""
	try:
		checked = service.check(page)
		if not checked.get("published"):
			return "Builder does not report the page as published."
		if not (checked.get("rendered") or {}).get("ok"):
			return "The page did not render without errors."
	except Exception:  # noqa: BLE001 - the page is already live; never surface a 500
		frappe.log_error(title="DeskAI Builder publish check failed")
		return "The page could not be checked after publishing."
	return None
