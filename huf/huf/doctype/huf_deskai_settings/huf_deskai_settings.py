import frappe
from frappe import _
from frappe.model.document import Document


class HufDeskAISettings(Document):
	def validate(self):
		if not self.flags.ignore_permissions:
			frappe.throw(_("Save DeskAI settings through the DeskAI settings form."), frappe.PermissionError)
