# Copyright (c) 2025, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

# Fields only the annotation workflow (huf.ai.evals.annotation) may change.
WORKFLOW_FIELDS = (
	"corrected_answer",
	"disposition",
	"review_status",
	"submitted_by",
	"submitted_at",
	"reviewed_by",
	"reviewed_at",
	"applied_ref_doctype",
	"applied_ref_name",
	"provenance_json",
)


class AgentRunFeedback(Document):
	def validate(self):
		"""Block direct edits (desk/REST) of workflow fields; they bypass approval separation."""
		if self.flags.annotation_workflow or frappe.session.user == "Administrator":
			return
		before = None if self.is_new() else self.get_doc_before_save()
		for field in WORKFLOW_FIELDS:
			old = before.get(field) if before else None
			if (self.get(field) or None) != (old or None):
				frappe.throw(
					_("{0} can only be changed through the annotation workflow.").format(self.meta.get_label(field)),
					frappe.PermissionError,
				)
