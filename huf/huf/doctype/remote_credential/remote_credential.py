# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

PROBE_FIELDS = ("tier", "escalation_capable", "remote_user", "remote_roles", "probe_reasons", "probed_at")


class RemoteCredential(Document):
	def validate(self):
		self._guard_probe_fields()
		self._reset_probe_on_key_change()

	def _guard_probe_fields(self):
		"""The tier and escalation flag come from the probe only (``apply_probe``), never from a form or API."""
		if self.flags.from_probe:
			return
		if self.is_new():
			for field in PROBE_FIELDS:
				self.set(field, None if field != "escalation_capable" else 0)
			return
		before = self.get_doc_before_save()
		for field in ("tier", "escalation_capable"):
			if before and self.get(field) != before.get(field):
				frappe.throw(_("The tier is set by the connection test and cannot be edited."))

	def _reset_probe_on_key_change(self):
		"""A new key (or a credential brought back from revoked) may belong to a different remote user: drop the tier and the derived server until re-tested."""
		if self.flags.from_probe or self.is_new():
			return
		unrevoked = self.has_value_changed("revoked") and not self.revoked
		if unrevoked or any(self.has_value_changed(f) for f in ("api_key", "api_secret", "site")):
			self.tier = ""
			self.escalation_capable = 0
			self.flags.retire_server = True

	def on_update(self):
		from huf.ai.remote_site import binding

		if self.revoked or self.flags.retire_server:
			binding.retire_derived_server(self)

	def on_trash(self):
		from huf.ai.remote_site import binding

		binding.retire_derived_server(self, delete=True)

	@frappe.whitelist()
	def test_connection(self):
		"""Run the probe, store the derived tier and return it. Needs write access to this credential."""
		frappe.only_for(("System Manager", "Huf Manager"))
		from huf.ai.remote_site import binding

		return binding.run_probe_for(self)
