# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class RunnerToken(Document):
	"""Hashed, pool-scoped runner credential. Created/rotated only through
	``huf.ai.runtime.runners`` (the secret is shown once and never stored)."""

	def has_permission(self, permission_type=None, verbose=False):
		from huf.permissions import has_capability

		user = frappe.session.user
		if user == "Administrator" or "System Manager" in frappe.get_roles(user):
			return True
		return has_capability(user, "runner.manage")
