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
		if not self.tls_verify:
			from huf.ai.outbound.ssrf import insecure_tls_allowed

			if not insecure_tls_allowed():
				frappe.throw(
					_("Turning off TLS verification needs developer mode or the site_config flag huf_remote_allow_insecure_tls.")
				)

	def on_update(self):
		"""A new address may be a different site: credentials tested against the old one are no longer classified."""
		if not self.is_new() and self.has_value_changed("site_url"):
			reset_credentials_for_site(self.name)
		if not self.is_new() and self.has_value_changed("enabled"):
			refresh_servers_for_site(self.name)


def refresh_servers_for_site(site_name):
	"""Make every derived MCP Server of ``site_name`` follow the site's enabled flag (and credential bindability)."""
	from huf.ai.remote_site import binding

	for cred in frappe.get_all("Remote Credential", filters={"site": site_name}, fields=["name", "mcp_server"]):
		if cred.mcp_server:
			binding.sync_derived_server_state(frappe.get_doc("Remote Credential", cred.name))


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
