import json

import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.runtime import workspaces


class HufWorkspace(Document):
	def autoname(self):
		self.name = frappe.generate_hash(length=10).lower()
		if self.backing == "docker_volume":
			self.volume_name = workspaces.volume_name(self.name)

	def validate(self):
		self.owner_user = self.owner_user or frappe.session.user
		if int(self.size_cap_mb or 0) < 0:
			frappe.throw(_("Size cap cannot be negative"))
		if self.dependency_manifest and isinstance(self.dependency_manifest, str):
			try:
				json.loads(self.dependency_manifest)
			except ValueError:
				frappe.throw(_("Dependency manifest must be valid JSON"))

	def on_trash(self):
		if frappe.db.exists("Workspace Binding", {"workspace": self.name}):
			frappe.throw(_("Remove this workspace's bindings before deleting it"), frappe.LinkExistsError)

	def after_delete(self):
		frappe.enqueue(
			"huf.ai.runtime.workspaces.remove_workspace_storage",
			queue="long",
			workspace_id=self.name,
			backing=self.backing,
			enqueue_after_commit=True,
		)


def has_permission(doc, ptype=None, user=None):
	user = user or frappe.session.user
	if workspaces.is_admin(user):
		return True
	if ptype in ("create", "write", "delete", "submit", "cancel"):
		return workspaces.has_manage(user)
	return doc.get("owner_user") == user or workspaces.has_manage(user)


def get_permission_query_conditions(user=None):
	user = user or frappe.session.user
	if workspaces.is_admin(user) or workspaces.has_manage(user):
		return ""
	return f"`tabHuf Workspace`.owner_user = {frappe.db.escape(user)}"  # noqa: S608 - escaped
