"""Whitelisted runtime API (T01-PR1)."""

import frappe


@frappe.whitelist()
def queue_health() -> dict:
	frappe.only_for("System Manager")
	from huf.ai.runtime.doctor import queue_health as _qh

	return _qh()


@frappe.whitelist()
def list_pools() -> list[dict]:
	"""Enabled Runtime Pools with live admission counts (read-only status table)."""
	if not frappe.has_permission("Runtime Pool", "read"):
		frappe.throw("Not permitted", frappe.PermissionError)
	from huf.ai.runtime.pools import pool_status

	return pool_status()
