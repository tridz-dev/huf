"""Permission helper for kinds whose write goes through a service layer instead of plain DocType permissions.

A role limited to a few capabilities (the Channel Builder Service preset) holds no Frappe DocPerm on flows, data tables or
solutions, so `frappe.has_permission` alone would refuse it. `allowed` accepts a caller who either passes the DocType
permission or holds the capability for the action. The check is always about the caller; the applier then writes with
`ignore_permissions` only after this returned True.
"""

from __future__ import annotations

import frappe


def allowed(doctype: str, action: str, capabilities: dict[str, str | tuple[str, ...]], doc=None) -> bool:
	"""May the caller `action` this DocType: DocType permission, or one of the capabilities listed for the action."""
	if action == "create":
		if frappe.has_permission(doctype, "create"):
			return True
	elif frappe.has_permission(doctype, action, doc=doc):
		return True
	wanted = capabilities.get(action) or capabilities.get("*") or ()
	if isinstance(wanted, str):
		wanted = (wanted,)
	if not wanted:
		return False
	from huf.permissions import has_capability

	return any(has_capability(frappe.session.user, cap) for cap in wanted)
