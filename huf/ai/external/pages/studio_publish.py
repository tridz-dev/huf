# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Publish one reviewed Studio draft for a page call whose approval a person has given.

Reuses the review and promotion steps of ``deskai.studio_publish_api``. Two things differ from DeskAI:
an access key has no browser session, so the live page is not fetched and the result says ``verified: "stored"``;
and the bundle build, which can take minutes, runs in a background job whose state ``huf_page_check`` reports.
"""

from __future__ import annotations

from typing import Any

import frappe

from huf.ai.deskai import studio_publish_api as native
from huf.ai.deskai.contracts import ContractError
from huf.ai.external.pages import studio
from huf.ai.external.pages.errors import STALE_FIX, PageError

BUILD_JOB = f"{__name__}.build_app"
BUILD_STATE_SECONDS = 7 * 24 * 3600


def _state_key(app: str) -> str:
	return f"huf:mcp-pages:build:{app}"


def build_state(app: str) -> str | None:
	"""``queued`` | ``built`` | ``failed`` for the last build started by a page publish, else None."""
	return frappe.cache.get_value(_state_key(app))


def _set_state(app: str, state: str) -> None:
	frappe.cache.set_value(_state_key(app), state, expires_in_sec=BUILD_STATE_SECONDS)


def _action(doc: Any, revision: str) -> dict[str, Any]:
	return {"args": {"app_name": doc.studio_app}, "target": {"docname": doc.name}, "expected_revision": revision}


def publish_review(page: Any, revision: str) -> dict[str, Any]:
	"""What the approver decides on. Refuses a stale revision or a page without a draft."""
	doc = studio.load(page, write=True)
	if str(revision) != str(doc.modified):
		raise PageError("stale_revision", "The page changed since that revision.", fix=STALE_FIX)
	if not doc.draft_blocks:
		raise PageError("nothing_to_publish", "The page has no draft to publish.")
	native._review(_action(doc, str(revision)), for_update=False)
	guest = bool(doc.allow_guest)
	return {
		"page": doc.name,
		"title": doc.page_title,
		"route": studio._route(studio._app_route(doc), doc.route),
		"revision": str(doc.modified),
		"digest": studio.digest(doc),
		"guest_visible": guest,
		"becomes_home": False,
		"replaces_live": bool(doc.published),
		"exposure": {
			"guest_visible": guest,
			"doctypes": sorted({r.get("document_type") for r in doc.get("resources") or [] if r.get("document_type")}),
		},
		"preview_url": studio._preview(doc),
	}


def publish(page: Any, revision: str, digest: str) -> dict[str, Any]:
	"""Promote exactly the approved draft. Runs inside the caller's savepoint."""
	name = studio.load(page, write=True).name
	app_name = frappe.db.get_value(studio.PAGE, name, "studio_app")
	try:
		doc, review = native._review(
			{"args": {"app_name": app_name}, "target": {"docname": name}, "expected_revision": str(revision)},
			for_update=True,
		)
		if studio.digest(doc) != digest:
			raise PageError("stale_revision", "The draft is not the one that was approved.", fix=STALE_FIX)
		doc.publish(known_modified=review["reviewed_revision"])
		native._require_promoted(doc, review)
	except ContractError as exc:
		raise PageError("refused", str(exc)) from exc
	build = "not_required"
	if native._can_build_bundle():
		build = "queued"
		_set_state(app_name, build)
		frappe.enqueue(BUILD_JOB, queue="long", timeout=1800, enqueue_after_commit=True, app=app_name)
	route = studio._route(review["app_route"], review["page_route"])
	return {
		"page": name,
		"published": True,
		"route": route,
		"url": frappe.utils.get_url(route),
		"revision": str(doc.modified),
		"verified": "stored",
		"build": build,
	}


def build_app(app: str) -> None:
	"""Background job: build the bundle of a published Studio app and record how it ended."""
	try:
		native._build_app(frappe.get_doc(studio.APP, app))
	except ContractError:
		_set_state(app, "failed")
		return
	_set_state(app, "built")
