# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Read-only status the Flow editor needs before it offers the Run in parallel step."""

import frappe
from frappe import _

from huf.ai.flow.parallel.safety import parallel_enabled


@frappe.whitelist()
def get_parallel_status() -> dict:
	"""Whether Flows may run steps in parallel (``Agent Settings.flow_parallel_enabled``).

	Open to anyone who can read Flows (it reveals one boolean) because the editor of a Huf User must show or hide the
	Run in parallel card, and Agent Settings itself is readable by System Managers only.
	"""
	from huf.ai.flow.app_scope.api_guards import guard_huf_only

	guard_huf_only()
	if not frappe.has_permission("Flow Definition", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return {"enabled": parallel_enabled()}
