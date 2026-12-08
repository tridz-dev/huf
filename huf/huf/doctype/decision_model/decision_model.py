# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
import frappe
from frappe import _
from frappe.model.document import Document


class DecisionModel(Document):
	def validate(self):
		_require_decision_admin()


def _require_decision_admin() -> None:
	"""Saving a model/deployment needs ``decision.admin`` (installs, patches and migrations are exempt)."""
	if frappe.flags.in_install or frappe.flags.in_patch or frappe.flags.in_migrate:
		return
	from huf.permissions import has_capability

	if not has_capability(frappe.session.user, "decision.admin"):
		frappe.throw(_("Only a Decision Runtime admin can change decision models and deployments."), frappe.PermissionError)
