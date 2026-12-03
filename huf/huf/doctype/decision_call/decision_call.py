# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
from frappe.model.document import Document


class DecisionCall(Document):
	def validate(self):
		from huf.ai.observability.guard import guard_trace_fields

		guard_trace_fields(self)
