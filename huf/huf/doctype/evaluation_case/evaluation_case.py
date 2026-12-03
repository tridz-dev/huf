import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.evals.dataset_io import normalize_case, validate_case_dict
from huf.huf.doctype.evaluation_dataset.evaluation_dataset import refresh_case_count


class EvaluationCase(Document):
	def validate(self):
		row = {k: self.get(k) for k in self.meta.get_valid_columns() if k not in ("name",)}
		errors = validate_case_dict(row)
		if errors:
			frappe.throw("<br>".join(errors), title=_("Invalid Evaluation Case"))
		for key, value in normalize_case(row).items():
			if key in self.meta.get_valid_columns():
				self.set(key, value)
		clash = frappe.db.exists(
			"Evaluation Case", {"dataset": self.dataset, "case_id": self.case_id, "name": ["!=", self.name]}
		)
		if clash:
			frappe.throw(_("Case ID {0} already exists in dataset {1}.").format(self.case_id, self.dataset))

	def _sync_count(self):
		if not self.flags.get("skip_case_count"):
			refresh_case_count(self.dataset)

	def on_update(self):
		self._sync_count()

	def after_delete(self):
		self._sync_count()
