"""Append-only trace span row for kinds that have no run row of their own (T03-PR3).

Rows are written only by ``huf.ai.observability.spans`` (``frappe.db.bulk_insert``); nobody creates,
edits or deletes them from desk (no create/write/delete permission). ``validate`` additionally
rejects any save of an existing row so a System Manager script cannot rewrite history by accident.
Retention is owned by T03-PR8.
"""

import frappe
from frappe import _
from frappe.model.document import Document


class AgentTraceSpan(Document):
	def validate(self):
		if not self.is_new() and not (frappe.flags.in_migrate or frappe.flags.in_install):
			frappe.throw(_("Agent Trace Span is append-only."), frappe.PermissionError)


def on_doctype_update():
	frappe.db.add_index("Agent Trace Span", ["trace_id", "started_at"], index_name="trace_started")
