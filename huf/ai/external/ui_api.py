# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Read-only endpoints behind the published-capability screens in the Huf app (T07-PR12).

Two endpoints, both read-only and both scoped to what the signed-in user may see:

* ``get_capability_publishing_status``: whether the site flag is on, and what the user may do.
* ``list_capability_requests``: approval requests that MCP clients raised for published
  capabilities, read from ``Agent Tool Confirmation``. A System Manager sees everyone's rows;
  anyone else sees only the requests made in their own name.

Gateway audit events are written as log lines (``huf.mcp_capabilities``), not to a table, so
this list covers only calls that needed approval. It is not a full audit trail.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.external.capabilities import feature_enabled
from huf.ai.external.invoke import APPROVAL_TOOL_PREFIX

CONFIRMATION_DOCTYPE = "Agent Tool Confirmation"
PUBLISHER_ROLE = "System Manager"
MAX_LIMIT = 200
_FIELDS = [
	"name", "tool", "state", "user", "creation", "expires_at", "decision",
	"decided_by", "decided_at", "error", "redacted_args", "summary",
]
STATES = frozenset({"pending", "approved", "denied", "expired", "executed", "failed"})


def _require_login() -> str:
	user = frappe.session.user
	if not user or user == "Guest":
		frappe.throw(_("Login required"), frappe.AuthenticationError)
	return user


def _is_publisher(user: str) -> bool:
	return user == "Administrator" or PUBLISHER_ROLE in frappe.get_roles(user)


@frappe.whitelist()
def get_capability_publishing_status() -> dict:
	"""Feature flag state plus what the caller may do. Reveals no configuration values."""
	user = _require_login()
	publisher = _is_publisher(user)
	return {
		"enabled": bool(feature_enabled()),
		"can_manage": bool(publisher and frappe.has_permission("MCP Published Capability", "write")),
		"can_view_all_requests": bool(publisher and frappe.has_permission(CONFIRMATION_DOCTYPE, "read")),
	}


def _clamp_limit(limit) -> int:
	try:
		value = int(limit)
	except (TypeError, ValueError):
		value = 50
	return max(1, min(value, MAX_LIMIT))


def _arguments(raw: str | None):
	try:
		bound = json.loads(raw or "{}")
	except ValueError:
		return {}
	return bound.get("arguments", {}) if isinstance(bound, dict) else {}


def _card(row: dict) -> dict | None:
	"""The request in words, for Huf's own actions (publishing a page). Their arguments mean nothing to a person."""
	if not (row.get("tool") or "").startswith(f"{APPROVAL_TOOL_PREFIX}@"):
		return None
	try:
		summary = json.loads(row.get("summary") or "{}")
	except ValueError:
		return None
	if not isinstance(summary, dict) or not summary.get("action"):
		return None
	facts = [str(line).partition(": ")[::2] for line in summary.get("arguments") or []]
	return {
		"title": summary["action"],
		"facts": [{"label": label, "value": value} for label, value in facts if label != "Preview"],
		"preview_url": summary.get("preview_url") or None,
		"shortened": bool(summary.get("arguments_truncated")),
	}


def _shape(row: dict) -> dict:
	return {
		"id": row["name"],
		"capability": (row.get("tool") or "")[len(APPROVAL_TOOL_PREFIX) :],
		"state": row.get("state"),
		"requested_by": row.get("user"),
		"requested_at": str(row.get("creation") or "") or None,
		"expires_at": str(row.get("expires_at") or "") or None,
		"decision": row.get("decision") or None,
		"decided_by": row.get("decided_by"),
		"decided_at": str(row.get("decided_at") or "") or None,
		"error": row.get("error") or None,
		"arguments": _arguments(row.get("redacted_args")),
		"card": _card(row),
	}


@frappe.whitelist()
def list_capability_requests(state=None, capability=None, limit=50) -> dict:
	"""Approval requests raised by MCP clients, newest first. Arguments are the redacted copy."""
	user = _require_login()
	filters: dict = {"tool": ("like", f"{APPROVAL_TOOL_PREFIX}%")}
	if state:
		if state not in STATES:
			frappe.throw(_("Invalid state"))
		filters["state"] = state
		if state == "pending":  # an expired request can no longer be decided, so it is not waiting
			filters["expires_at"] = (">", now_datetime())
	if capability:
		filters["tool"] = f"{APPROVAL_TOOL_PREFIX}{capability}"
	all_users = _is_publisher(user) and frappe.has_permission(CONFIRMATION_DOCTYPE, "read")
	if not all_users:
		filters["user"] = user
	query = dict(
		filters=filters, fields=_FIELDS, order_by="creation desc", limit_page_length=_clamp_limit(limit)
	)
	# Publishers read through get_list (permission-checked); everyone else only ever sees rows
	# filtered to their own user name above.
	rows = frappe.get_list(CONFIRMATION_DOCTYPE, **query) if all_users else frappe.get_all(CONFIRMATION_DOCTYPE, **query)
	return {"requests": [_shape(r) for r in rows], "scope": "all" if all_users else "own"}
