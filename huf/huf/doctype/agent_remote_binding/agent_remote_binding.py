# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

CODE_REPORT_ADMIN_ROLES = ("System Manager", "Huf Manager")
CODE_REPORTS_ACK_TEXT = (
	"Code reports run raw SQL/Python on the remote site and ignore User Permissions. "
	"This agent may see rows its user cannot see in lists."
)


def check_code_report_flags(allow, ack, previous_allow=0, roles=None):
	"""Return an error string or None. Only admins may turn code reports on; turning them on needs the ack.

	``previous_allow`` is the stored value: leaving an already-enabled row unchanged is not an escalation.
	"""
	if not allow:
		return None
	if not previous_allow and not (set(roles or ()) & set(CODE_REPORT_ADMIN_ROLES)):
		return _("Only a System Manager or Huf Manager can allow code reports.")
	if not ack:
		return _("Confirm that code reports ignore User Permissions before allowing them.")
	return None


TRACKED_FLAGS = ("allow_code_reports", "code_reports_ack")


def _record_flag_changes(agent_doc, row, before):
	"""Log a changed code-report flag as an Info comment on the Agent: old -> new and who. No secrets involved."""
	changes = [
		f"{field}: {int(before.get(field) or 0)} -> {int(row.get(field) or 0)}"
		for field in TRACKED_FLAGS
		if int(before.get(field) or 0) != int(row.get(field) or 0)
	]
	if not changes or not agent_doc.get("name"):
		return
	label = row.get("credential") or row.get("name") or ""
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": agent_doc.doctype,
			"reference_name": agent_doc.name,
			"content": _("Remote binding {0} changed by {1}: {2}").format(
				label, frappe.session.user, "; ".join(changes)
			),
		}
	).insert(ignore_permissions=True)


def validate_rows(agent_doc, roles=None):
	"""Run the code-report rule over an Agent's remote_bindings (child validate is not called by Frappe)."""
	roles = roles if roles is not None else frappe.get_roles()
	for row in agent_doc.get("remote_bindings") or []:
		before = {}
		if row.get("name") and not row.is_new():
			before = (
				frappe.db.get_value("Agent Remote Binding", row.name, list(TRACKED_FLAGS), as_dict=True) or {}
			)
		previous = before.get("allow_code_reports") or 0
		error = check_code_report_flags(row.get("allow_code_reports"), row.get("code_reports_ack"), previous, roles)
		if error:
			frappe.throw(error, title=_("Code reports"))
		_record_flag_changes(agent_doc, row, before)


class AgentRemoteBinding(Document):
	def validate(self):
		error = check_code_report_flags(self.allow_code_reports, self.code_reports_ack, 0, frappe.get_roles())
		if error:
			frappe.throw(error, title=_("Code reports"))
