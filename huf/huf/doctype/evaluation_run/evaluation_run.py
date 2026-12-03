import frappe
from frappe import _
from frappe.model.document import Document

MAX_CONCURRENCY = 4


class EvaluationRun(Document):
	def validate(self):
		if not 1 <= (self.concurrency or 1) <= MAX_CONCURRENCY:
			frappe.throw(_("Concurrency must be between 1 and {0}.").format(MAX_CONCURRENCY))
		if self.baseline_run and self.baseline_run == self.name:
			frappe.throw(_("A run cannot be its own baseline."))
