# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class Runner(Document):
	def validate(self):
		from huf.ai.runtime import runners

		if not frappe.db.exists("Runtime Pool", self.pool):
			frappe.throw(_("Runtime Pool {0} does not exist.").format(self.pool), frappe.ValidationError)
		if not self.is_new() and self.has_value_changed("pool"):
			frappe.throw(
				_("A runner cannot be moved to another pool. Create a new runner (and token) instead."),
				frappe.ValidationError,
			)
		self.capabilities = runners.dump_capabilities(runners.normalize_capabilities(self.capabilities))
		self.capability_warning = "; ".join(runners.capability_warnings(self.pool, self.capabilities)) or None
		if self.disabled:
			self.status = "Disabled"
		elif self.status == "Disabled":
			self.status = "Offline"

	def on_update(self):
		if self.disabled:
			from huf.ai.runtime import runners

			runners.forget(self.name)

	def has_permission(self, permission_type=None, verbose=False):
		from huf.permissions import has_capability

		user = frappe.session.user
		if user == "Administrator" or "System Manager" in frappe.get_roles(user):
			return True
		return has_capability(user, "runner.manage")
