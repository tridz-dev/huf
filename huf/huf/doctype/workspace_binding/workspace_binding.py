import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.runtime import workspaces


class WorkspaceBinding(Document):
	def validate(self):
		user = frappe.session.user
		owner = frappe.db.get_value("Huf Workspace", self.workspace, "owner_user")
		if owner is None and not frappe.db.exists("Huf Workspace", self.workspace):
			frappe.throw(_("Workspace {0} not found").format(self.workspace))
		if not workspaces._owner_ok(owner, user):
			frappe.throw(_("Cross-tenant binding denied"), frappe.PermissionError)
		workspaces.check_bound_permission(self.bound_doctype, self.bound_name, self.mode, user)
		if (
			self.is_new()
			and not self.disabled
			and frappe.db.exists(
				"Workspace Binding",
				{"bound_doctype": self.bound_doctype, "bound_name": self.bound_name, "disabled": 0},
			)
		):
			frappe.throw(
				_("{0} {1} already has an active workspace binding").format(
					self.bound_doctype, self.bound_name
				)
			)


def has_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	if workspaces.is_admin(user):
		return True
	if workspaces.has_manage(user):
		return True
	if ptype in ("create", "write", "delete"):
		return False
	return frappe.db.get_value("Huf Workspace", doc.get("workspace"), "owner_user") == user


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if workspaces.is_admin(user) or workspaces.has_manage(user):
		return ""
	return (
		"`tabWorkspace Binding`.workspace in "
		f"(select name from `tabHuf Workspace` where owner_user = {frappe.db.escape(user)})"  # noqa: S608 - escaped
	)
