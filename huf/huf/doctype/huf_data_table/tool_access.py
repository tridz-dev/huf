"""Access check for the Data Table row tools (list/add/update/delete_table_row).

The row tools used to share the builder guard (System Manager or Huf Manager only), so a Flow
tool step that reads or writes a row failed for any run user without those roles, even one whose
Huf role grants the matching ``data.records.*`` capability and holds the generated table's
DocPerm (the Channel Builder Service preset, Q-45).

Rule: a builder role keeps the old path (builder role + Huf Data Table registry permission).
Anyone else needs a capability for the action; the generated ``HF *`` DocType permission is
checked by the tool itself in both cases, and is what limits a user to their own rows.
"""

import frappe
from frappe import _

from huf.permissions import has_capability

BUILDER_ROLES = ("System Manager", "Huf Manager")

# action -> (registry permission for builder roles, capabilities that open the tool)
_ACTIONS = {
	"read": ("read", ("data.tables.manage", "data.records.view_all", "data.records.view_own")),
	"create": ("write", ("data.tables.manage", "data.records.create")),
	"write": ("write", ("data.tables.manage", "data.records.edit_all", "data.records.edit_own")),
	"delete": ("write", ("data.tables.manage", "data.records.edit_all", "data.records.edit_own")),
}


def require_row_access(action: str) -> None:
	"""Throw PermissionError unless the session user may use a row tool for ``action``."""
	registry_perm, capabilities = _ACTIONS[action]
	if set(frappe.get_roles()) & set(BUILDER_ROLES):
		if not frappe.has_permission("Huf Data Table", registry_perm):
			frappe.throw(
				_("You don't have permission to {0} Huf Data Table records.").format(registry_perm),
				frappe.PermissionError,
			)
		return
	user = frappe.session.user
	if not any(has_capability(user, cap) for cap in capabilities):
		frappe.throw(
			_("Your role does not allow this on data table rows."),
			frappe.PermissionError,
		)
