"""Which rows of a generated data table a user reads in ``get_table_records`` (Q-24).

DocPerm rows exist only for Huf roles with a dedicated Frappe role, so a user can hold a ``data.records.*`` read
capability with no DocPerm, or only an owner-only one. The capability decides the scope then.
"""

import frappe
from frappe import _

from huf.permissions import has_capability

_MANAGE_CAPABILITY = "data.tables.manage"


def apply_read_scope(doctype_name: str, query: dict) -> bool:
	"""Narrow ``query`` to the user's scope; True when the read must skip DocPerm checks (capability read)."""
	scope = _record_read_scope(doctype_name)
	if scope == "own":
		query["filters"] = _with_owner_filter(query["filters"], frappe.session.user)
	return scope != "docperm"


def _record_read_scope(doctype_name: str) -> str:
	"""How the session user reads a generated table's rows: "docperm", "all" or "own".

	DocPerm rows are written only for Huf roles with a dedicated Frappe role, so a user can hold a
	``data.records.*`` read capability (a stored Huf User Role, or a custom role that shares a backing
	role) with no DocPerm or only an owner-only one. The capability decides the scope then; the DocPerm
	path stays whenever it already gives that scope. Only registered data tables are read by capability.
	"""
	from frappe.permissions import get_role_permissions

	user = frappe.session.user
	perms = get_role_permissions(doctype_name, user)
	docperm_read = bool(perms.get("read"))
	docperm_all = docperm_read and "read" not in (perms.get("if_owner") or {})
	wants_all = has_capability(user, _MANAGE_CAPABILITY) or has_capability(user, "data.records.view_all")
	if docperm_all or (docperm_read and not wants_all):
		return "docperm"
	if not frappe.db.exists("Huf Data Table", {"doctype_name": doctype_name}):
		frappe.throw(_("Unknown data table: {0}").format(doctype_name), frappe.DoesNotExistError)
	if wants_all:
		return "all"
	if has_capability(user, "data.records.view_own"):
		return "own"
	frappe.throw(_("You don't have permission to view data tables."), frappe.PermissionError)


def _with_owner_filter(filters, user: str):
	"""Add ``owner = user`` to filters given as a dict or a list."""
	if not filters:
		return {"owner": user}
	if isinstance(filters, dict):
		return {**filters, "owner": user}
	return [*filters, ["owner", "=", user]]
