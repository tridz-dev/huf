# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Flow Version: one immutable snapshot of a flow's definition, written when the flow is published.

Rows are created only by ``huf.ai.flow.versions.service`` and are never changed or removed afterwards (history is
append-only: a rollback adds a new version). Reading follows read access to the flow.
"""

import frappe
from frappe import _
from frappe.model.document import Document

#: Set by the service when it prunes old rows or deletes a flow's whole history.
DELETE_FLAG = "allow_flow_version_delete"


class FlowVersion(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("A Flow Version cannot be changed after it is created."), frappe.PermissionError)

	def db_set(self, *args, **kwargs):
		frappe.throw(_("A Flow Version cannot be changed after it is created."), frappe.PermissionError)

	def before_rename(self, old, new, merge=False):
		frappe.throw(_("A Flow Version cannot be renamed."), frappe.PermissionError)

	def on_trash(self):
		if not frappe.flags.get(DELETE_FLAG):
			frappe.throw(_("A Flow Version cannot be deleted."), frappe.PermissionError)


def has_permission(doc, ptype=None, user=None, debug=False):
	"""Read when the user may read the flow; nothing else is ever allowed through the permission system."""
	if ptype not in (None, "read", "select", "report"):
		return False
	flow = doc.get("flow") if hasattr(doc, "get") else None
	if not flow:
		return True  # a list check without a document: the query condition narrows the rows
	return bool(frappe.has_permission("Flow Definition", "read", doc=flow, user=user or frappe.session.user))


def get_permission_query_conditions(user=None):
	"""Only versions of flows the user may list."""
	from huf.huf.doctype.flow_definition.flow_definition import get_permission_query_conditions as flows

	cond = flows(user)
	if not cond:
		return None
	return f"`tabFlow Version`.`flow` in (select `name` from `tabFlow Definition` where {cond})"  # noqa: S608 - cond is built by Flow Definition with escaped values
