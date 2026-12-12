from frappe.model.document import Document


class AIBilledCost(Document):
	"""One billed amount per account / UTC day / model / scope / line item. Written by ``huf.ai.billing.sync``."""

	def autoname(self):
		from huf.ai.billing.sync import billed_row_name

		self.name = billed_row_name(self.billing_account, str(self.date), self.model, self.scope, self.line_item)
