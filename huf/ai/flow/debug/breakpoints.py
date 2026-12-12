"""Breakpoints: per user and flow, kept in the cache (never in the flow definition).

A test run started by a user stops before any step that user marked. Resuming continues from that step.
"""

from __future__ import annotations

import frappe

BREAKPOINT_TTL_SECONDS = 24 * 3600
MAX_BREAKPOINTS = 50


def _key(user: str, flow_id: str) -> str:
	return f"huf_flow_bp:{user}:{flow_id}"


def get(flow_id: str, user: str | None = None) -> list[str]:
	return list(frappe.cache.get_value(_key(user or frappe.session.user, flow_id)) or [])


def set_one(flow_id: str, node_id: str, enabled: bool = True, user: str | None = None) -> list[str]:
	user = user or frappe.session.user
	nodes = get(flow_id, user)
	if enabled and node_id not in nodes:
		if len(nodes) >= MAX_BREAKPOINTS:
			frappe.throw(frappe._("Too many breakpoints on this flow."))
		nodes.append(node_id)
	elif not enabled and node_id in nodes:
		nodes.remove(node_id)
	frappe.cache.set_value(_key(user, flow_id), nodes, expires_in_sec=BREAKPOINT_TTL_SECONDS)
	return nodes


def is_set(flow_run, node_id: str) -> bool:
	"""Whether the run's owner marked this step."""
	flow_id = getattr(flow_run, "flow_id", None)
	owner = getattr(flow_run, "owner", None)
	return bool(flow_id and owner and node_id in get(flow_id, owner))
