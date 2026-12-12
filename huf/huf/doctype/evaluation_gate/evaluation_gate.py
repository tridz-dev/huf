import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt


class EvaluationGate(Document):
	def validate(self):
		from huf.ai.evals.gates import parse_datasets, parse_required_metrics

		datasets = parse_datasets(self.datasets)
		if not datasets:
			frappe.throw(_("At least one Evaluation Dataset is required."))
		for ds in datasets:
			if not frappe.db.exists("Evaluation Dataset", ds):
				frappe.throw(_("Evaluation Dataset {0} does not exist.").format(ds))
		self.datasets = "\n".join(datasets)
		if not 0 <= flt(self.min_pass_rate) <= 100:
			frappe.throw(_("Min Pass Rate must be between 0 and 100."))
		if flt(self.max_regression) < 0 or flt(self.max_cost_per_run) < 0:
			frappe.throw(_("Max Regression and Max Cost must not be negative."))
		if cint(self.gate_ttl_hours) <= 0:
			self.gate_ttl_hours = 24
		parse_required_metrics(self.required_metrics, strict=True)
