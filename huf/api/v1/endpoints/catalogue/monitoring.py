"""Monitoring read endpoints: run health counts and recent failed runs.

Visibility mirrors `runs.py`: Huf managers / System Managers see every run;
everyone else only sees runs of conversations they own. Frappe's own
read permission on Agent Run is applied on top (via `frappe.get_list`).
"""

from __future__ import annotations

import frappe
from frappe.utils import add_to_date, now_datetime

from huf.api.v1.context import RequestContext
from huf.api.v1.endpoints.catalogue._common import iso, page_envelope, parse_paging
from huf.api.v1.errors import AuthorizationError, ValidationError
from huf.api.v1.scopes import require_scope

SCOPE = "runs:read"
PRIVILEGED_ROLES = {"System Manager", "Huf Manager"}
DEFAULT_WINDOW_HOURS = 24
MAX_WINDOW_HOURS = 24 * 30
ERROR_TRUNCATE = 500
STATUS_NAMES = {"Queued": "queued", "Started": "running", "Success": "completed", "Failed": "failed"}


def _visibility_filters(user: str) -> dict:
	if PRIVILEGED_ROLES & set(frappe.get_roles(user)):
		return {}
	owned = frappe.get_all("Agent Conversation", filters={"owner": user}, pluck="name", limit_page_length=0)
	return {"conversation": ["in", owned or ["__none__"]]}


def _check_read():
	if not frappe.has_permission("Agent Run", "read"):
		raise AuthorizationError("You are not permitted to read agent runs.")


def _window_start(form: dict):
	raw = form.get("window_hours")
	hours = DEFAULT_WINDOW_HOURS
	if raw not in (None, ""):
		try:
			hours = int(raw)
		except (TypeError, ValueError):
			raise ValidationError("window_hours must be an integer.") from None
	if not 1 <= hours <= MAX_WINDOW_HOURS:
		raise ValidationError(f"window_hours must be between 1 and {MAX_WINDOW_HOURS}.")
	return hours, add_to_date(now_datetime(), hours=-hours)


def handle_health(context: RequestContext) -> dict:
	"""GET /huf/api/v1/monitoring/health - run counts by public status in a window."""
	require_scope(context, SCOPE)
	_check_read()
	hours, since = _window_start(frappe.local.form_dict)
	filters = {**_visibility_filters(context.user), "creation": [">=", since]}
	rows = frappe.get_list(
		"Agent Run",
		filters=filters,
		fields=["status", {"COUNT": "name", "as": "total"}],
		group_by="status",
		limit_page_length=0,
	)
	counts = {name: 0 for name in STATUS_NAMES.values()}
	for row in rows:
		counts[STATUS_NAMES.get(row["status"], (row["status"] or "unknown").lower())] = row["total"]
	total = sum(counts.values())
	failed = counts["failed"]
	return {
		"status": "ok",
		"window_hours": hours,
		"since": iso(since),
		"runs": counts,
		"total_runs": total,
		"failure_rate": round(failed / total, 4) if total else 0.0,
	}


def handle_failed_runs(context: RequestContext) -> dict:
	"""GET /huf/api/v1/monitoring/failed-runs - most recent failed runs."""
	require_scope(context, SCOPE)
	_check_read()
	form = frappe.local.form_dict
	limit, offset = parse_paging(form)
	_, since = _window_start(form)
	filters = {"status": "Failed", **_visibility_filters(context.user), "creation": [">=", since]}
	if form.get("agent_id"):
		filters["agent"] = form.get("agent_id")
	rows = frappe.get_list(
		"Agent Run",
		filters=filters,
		fields=[
			"name",
			"agent",
			"conversation",
			"error_code",
			"error_message",
			"start_time",
			"end_time",
			"creation",
		],
		order_by="creation desc",
		limit_start=offset,
		limit_page_length=limit + 1,
	)
	has_more = len(rows) > limit
	items = [
		{
			"id": r["name"],
			"agent_id": r["agent"],
			"conversation_id": r["conversation"],
			"status": "failed",
			"error_code": r["error_code"],
			"error_message": (r["error_message"] or "")[:ERROR_TRUNCATE] or None,
			"started_at": iso(r["start_time"]),
			"ended_at": iso(r["end_time"]),
			"created_at": iso(r["creation"]),
		}
		for r in rows[:limit]
	]
	return page_envelope(items, limit, offset, has_more)
