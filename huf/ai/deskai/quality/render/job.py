"""Post-apply render of the real result, as a background job.

After a DeskAI apply commits, `enqueue_result_render` queues one job that renders the created
route at 1440 and 390 as the proposing user, runs the W6 live checks (4xx responses, console
errors, horizontal overflow at 390), stores the PNGs as private Files attached to the approval
record, and caches a small summary. Screenshots and findings never enter signed action args or
the approval hash; the card fetches them with `render_result` after Apply.
"""

# ruff: noqa: BLE001

from __future__ import annotations

import json
import os
import re
import tempfile
from typing import Any

import frappe

from huf.ai.api_support import require_permission

JOB = "huf.ai.deskai.quality.render.job.run_result_render"
APPROVAL_DOCTYPE = "Huf DeskAI Action Approval"
CACHE_PREFIX = "huf-deskai-render:"
CACHE_TTL = 24 * 3600
ROUTE_PREFIXES = ("/app/", "/desk/", "/dev/")
# The two whitelisted reads that serve a Builder draft; nothing else with a query string is rendered.
BUILDER_PREVIEW = re.compile(
	r"/api/method/(?:builder\.api\.get_page_preview_html|huf\.ai\.deskai\.builder_authoring\.store\.preview\.page)"
	r"\?page=[A-Za-z0-9_-]+"
)


def result_route(outcome: dict[str, Any]) -> str | None:
	"""Pick the route to render from an apply outcome; only same-site desk, studio and Builder preview paths."""
	for key in ("preview_url", "route"):
		value = outcome.get(key)
		if isinstance(value, str) and (value.startswith(ROUTE_PREFIXES) or BUILDER_PREVIEW.fullmatch(value)):
			return value
	return None


def enqueue_result_render(approval_id: str, outcome: dict[str, Any]) -> bool:
	"""Queue the render after commit. Never raises: rendering must not affect the apply."""
	route = result_route(outcome)
	if not route or not approval_id:
		return False
	try:
		frappe.cache().set_value(CACHE_PREFIX + approval_id, {"status": "queued"}, expires_in_sec=CACHE_TTL)
		frappe.enqueue(
			JOB,
			queue="long",
			approval_id=approval_id,
			route=route,
			user=frappe.session.user,
			enqueue_after_commit=True,
			timeout=300,
		)
	except Exception:
		return False
	return True


def live_findings(rendered: dict) -> list[dict]:
	"""W6 checks on the live render, in the same finding shape as quality.checks."""
	out = []
	for err in rendered.get("http_errors", []):
		if err.get("status", 0) >= 400:
			out.append(_finding("http_error", f"{err.get('width')}px", f"A request returned {err['status']}.", "Fix the failing resource or binding."))
	for row in rendered.get("overflow", []):
		if row.get("width") == 390:
			out.append(_finding("mobile_overflow", "390px", "The page scrolls sideways on a phone.", "Stack or wrap wide blocks."))
	return out


def _finding(check, where, message, fix):
	return {"check": check, "severity": "warn", "where": where, "message": message, "fix": fix}


def _storage_state(user: str, site_url: str, out_dir: str) -> tuple[str, str]:
	from urllib.parse import urlparse

	from frappe.sessions import Session

	frappe.set_user(user)
	session = Session(user=user, resume=False)
	cookie = {"name": "sid", "value": session.sid, "domain": urlparse(site_url).hostname, "path": "/", "httpOnly": True, "secure": False, "sameSite": "Lax", "expires": -1}
	path = os.path.join(out_dir, "state.json")
	with open(path, "w") as handle:
		json.dump({"cookies": [cookie], "origins": []}, handle)
	return path, session.sid


def _drop_session(sid) -> None:
	if not sid:
		return
	try:
		from frappe.sessions import delete_session

		delete_session(sid, reason="Render finished")
	except Exception:  # noqa: BLE001 - cleanup must not mask the render outcome
		pass


def run_result_render(approval_id: str, route: str, user: str) -> dict:
	from huf.ai.deskai.quality.render import attach_screenshots, render_route

	sid = None
	try:
		site_url = frappe.utils.get_url()
		with tempfile.TemporaryDirectory(prefix="deskai-render-") as tmp:
			state, sid = _storage_state(user, site_url, tmp)
			try:
				rendered = render_route(site_url, route, state, tmp)
			finally:
				_drop_session(sid)
			frappe.set_user("Administrator")
			urls = attach_screenshots(rendered, (APPROVAL_DOCTYPE, approval_id))
		summary = {
			"status": "done",
			"route": route,
			"screenshots": [{"width": s["width"], "url": u} for s, u in zip(rendered["shots"], urls, strict=True)],
			"findings": live_findings(rendered),
			"console_errors": len(rendered.get("console", [])),
		}
		frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	except Exception as exc:
		summary = {"status": "failed", "error": type(exc).__name__}
	frappe.cache().set_value(CACHE_PREFIX + approval_id, summary, expires_in_sec=CACHE_TTL)
	return summary


@frappe.whitelist(methods=["GET", "POST"])
def render_result(approval_id: str | None = None) -> dict:
	"""Return the cached render summary to the user who proposed it (poll until not queued)."""
	if not approval_id or not isinstance(approval_id, str):
		frappe.throw("approval_id is required", frappe.ValidationError)
	actor = frappe.db.get_value(APPROVAL_DOCTYPE, approval_id, "actor")
	require_permission(
		bool(actor) and (actor == frappe.session.user or "System Manager" in frappe.get_roles()),
		"Not permitted",
	)
	return frappe.cache().get_value(CACHE_PREFIX + approval_id) or {"status": "none"}
