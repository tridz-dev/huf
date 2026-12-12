import frappe
from frappe import _
from frappe.model.document import Document

ENABLED_TARGET_TYPES = ("Agent", "Knowledge Source")


def refresh_case_count(dataset: str) -> int:
	"""Recompute case_count with a single count query."""
	count = frappe.db.count("Evaluation Case", {"dataset": dataset})
	frappe.db.set_value("Evaluation Dataset", dataset, "case_count", count, update_modified=False)
	return count


class EvaluationDataset(Document):
	def validate(self):
		if self.target_type not in ENABLED_TARGET_TYPES:
			frappe.throw(_("Target type {0} is not supported yet.").format(self.target_type))
		if self.target_type != "Agent" and self.target_agent:
			frappe.throw(_("Target Agent only applies to Agent datasets."))

	def on_trash(self):
		frappe.db.delete("Evaluation Case", {"dataset": self.name})
