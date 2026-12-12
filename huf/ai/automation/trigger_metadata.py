"""Reference DocType choices for the Automation Trigger editor."""

import frappe
from frappe import _
from frappe.permissions import get_doctypes_with_read


@frappe.whitelist(methods=["GET"])
def list_reference_doctypes():
	if not frappe.has_permission("Automation Trigger", "read"):
		frappe.throw(_("Not permitted to view automation triggers."), frappe.PermissionError)
	readable = get_doctypes_with_read(frappe.session.user)
	if not readable:
		return []
	return frappe.get_all(
		"DocType",
		filters={"name": ["in", readable], "istable": 0},
		fields=["name"],
		order_by="name asc",
	)
