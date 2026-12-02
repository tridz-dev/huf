"""Whitelisted runtime API (T01-PR1)."""

import frappe


@frappe.whitelist()
def queue_health() -> dict:
	frappe.only_for("System Manager")
	from huf.ai.runtime.doctor import queue_health as _qh

	return _qh()
