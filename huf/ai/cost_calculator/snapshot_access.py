# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Read access to a run's price snapshot, with negotiated discount details redacted.

The snapshot field is permlevel 1 (System Manager only). Everyone who can read the
run gets the snapshot through here, minus the negotiated discount rates, list cost
and net cost unless they are a System Manager.
"""

import json

import frappe


def redact_snapshot(snapshot: dict | None, show_discount_details: bool) -> dict | None:
	"""Copy of the snapshot with negotiated discount details removed when not allowed."""
	if not isinstance(snapshot, dict) or show_discount_details:
		return snapshot
	out = dict(snapshot)
	discount = out.get("discount")
	if isinstance(discount, dict):
		out["discount"] = {"applied": bool(discount.get("applied")), "redacted": True}
	# list_cost minus cost would reveal the discount, so drop it when one was applied
	if isinstance(discount, dict) and discount.get("applied"):
		out.pop("list_cost", None)
	return out


def _can_see_discount_details() -> bool:
	return "System Manager" in frappe.get_roles()


@frappe.whitelist()
def get_run_pricing_snapshot(run: str) -> dict | None:
	"""The run's price snapshot as the caller may see it (None for runs without one)."""
	frappe.has_permission("Agent Run", "read", run, throw=True)
	raw = frappe.db.get_value("Agent Run", run, "pricing_snapshot")
	if not raw:
		return None
	try:
		snapshot = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		return None
	return redact_snapshot(snapshot, _can_see_discount_details())
