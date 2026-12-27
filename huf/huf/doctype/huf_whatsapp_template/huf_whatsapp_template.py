import frappe
from frappe import _
from frappe.model.document import Document


class HufWhatsAppTemplate(Document):
	"""Huf's own record of one WhatsApp template of a gateway, keyed by (gateway, template_name, language).

	Written by the direct-mode template code under ``ai/whatsapp`` (create, sync, status webhook); it does not depend on
	``frappe_whatsapp``. Rows are managed by code: use the store module, not the desk form.
	"""

	def validate(self):
		clash = frappe.db.exists(
			"Huf WhatsApp Template",
			{
				"gateway": self.gateway,
				"template_name": self.template_name,
				"language": self.language,
				"name": ["!=", self.name],
			},
		)
		if clash:
			frappe.throw(_("The template {0} ({1}) already exists for this gateway.").format(self.template_name, self.language))
