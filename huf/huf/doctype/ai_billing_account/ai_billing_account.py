import frappe
from frappe import _
from frappe.model.document import Document

# billing_api -> provider brand it can serve
_BRANDS = {"OpenAI Costs": "openai", "Anthropic Cost Report": "anthropic"}


class AIBillingAccount(Document):
	def validate(self):
		brand = frappe.db.get_value("AI Provider", self.provider, "provider_brand")
		expected = _BRANDS.get(self.billing_api)
		if expected and brand and brand != expected:
			frappe.throw(_("{0} needs an AI Provider with brand {1}.").format(self.billing_api, expected))
		if (self.lookback_days or 0) < 1 or (self.lookback_days or 0) > 31:
			frappe.throw(_("Lookback must be between 1 and 31 days."))
