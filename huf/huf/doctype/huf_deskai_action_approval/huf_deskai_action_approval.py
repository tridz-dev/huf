"""Server-owned, append-only DeskAI approval state."""

import frappe
from frappe.model.document import Document


class HufDeskAIActionApproval(Document):
	def validate(self):
		if not self.flags.deskai_server_write:
			frappe.throw("DeskAI approvals can only be changed by the server", frappe.PermissionError)

	def has_permission(self, permtype="read", *, debug=False, user=None):
		return bool(self.flags.deskai_server_write and self.flags.ignore_permissions)
