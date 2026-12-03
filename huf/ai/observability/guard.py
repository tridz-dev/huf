"""Write guard for trace identity fields on run rows.

Once a trace id is set it is server state: a later save may not change or clear it. Filling an
empty field is allowed so a writer can stamp ids after insert. Server code that must rewrite ids
uses ``frappe.db.set_value``, which bypasses ``validate``.
"""

import frappe
from frappe import _

from huf.ai.observability.ids import TRACE_FIELDS


def guard_trace_fields(doc) -> None:
	if doc.is_new() or frappe.flags.in_migrate or frappe.flags.in_install:
		return
	before = doc.get_doc_before_save()
	if before is None:
		return
	for fieldname in TRACE_FIELDS:
		old = before.get(fieldname)
		if old and doc.get(fieldname) != old:
			frappe.throw(
				_("{0} of {1} is managed by the server.").format(fieldname, doc.doctype),
				frappe.PermissionError,
			)
