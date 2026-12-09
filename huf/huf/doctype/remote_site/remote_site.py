# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.remote_site import policy


class RemoteSite(Document):
	def validate(self):
		root, error = policy.normalise_site_url(self.site_url)
		if error:
			frappe.throw(_(error))
		self.site_url = root

	def on_update(self):
		"""A new address may be a different site: credentials tested against the old one are no longer classified."""
		if not self.is_new() and self.has_value_changed("site_url"):
			reset_credentials_for_site(self.name)


def reset_credentials_for_site(site_name):
	"""Clear the tier on every credential of ``site_name`` and disable their derived MCP Server rows."""
	from huf.ai.remote_site import binding

	for cred in frappe.get_all("Remote Credential", filters={"site": site_name}, fields=["name", "mcp_server"]):
		frappe.db.set_value(
			"Remote Credential",
			cred.name,
			{"tier": "", "escalation_capable": 0, "probed_at": None},
			update_modified=False,
		)
		binding.retire_derived_server(frappe._dict(name=cred.name, mcp_server=cred.mcp_server))
