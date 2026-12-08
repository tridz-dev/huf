"""Server-owned record of one staged app build."""

import frappe
from frappe.model.document import Document


class HufDeskAIBuildRun(Document):
	def validate(self):
		if not self.flags.deskai_server_write:
			frappe.throw("DeskAI build runs can only be changed by the server", frappe.PermissionError)
