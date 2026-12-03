import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.runtime import snapshots, workspaces


class WorkspaceSnapshot(Document):
	def validate(self):
		if not self.is_new():
			return
		self.created_by = self.created_by or frappe.session.user

	def on_trash(self):
		snapshots.delete_archive(self)


def has_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	if workspaces.is_admin(user):
		return True
	owner = frappe.db.get_value("Huf Workspace", doc.get("workspace"), "owner_user")
	if ptype in ("create", "write", "delete", "submit", "cancel"):
		return workspaces.has_manage(user) and workspaces._owner_ok(owner, user)
	return owner == user or workspaces.has_manage(user)


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if workspaces.is_admin(user) or workspaces.has_manage(user):
		return ""
	return (
		"`tabWorkspace Snapshot`.workspace in (select name from `tabHuf Workspace` "
		f"where owner_user = {frappe.db.escape(user)})"
	)
