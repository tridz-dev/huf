import frappe
from frappe.model.document import Document


class AIPriceDiscrepancy(Document):
	"""One row per (model, rate, active source, other source). Written by ``huf.ai.price_sync.price_check``."""

	def autoname(self):
		from huf.ai.price_sync.price_check import discrepancy_name

		self.name = discrepancy_name(self.ai_model, self.field, self.active_source, self.other_source)
