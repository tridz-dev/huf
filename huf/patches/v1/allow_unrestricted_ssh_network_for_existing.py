"""Keep SSH working on sites that already use it after the SSH network policy started failing closed.

An agent whose Execution Profile names no Network Access Policy used to reach any SSH host. That now
needs the explicit ``huf_ssh_allow_unrestricted_network`` site config opt-out. A site that already has
SSH Connection records gets the opt-out set so nothing stops working; sites without any stay closed.
Re-running changes nothing, and an operator's own value for the key is never overwritten.
"""

import frappe

CONFIG_KEY = "huf_ssh_allow_unrestricted_network"


def execute():
	if not frappe.db.exists("DocType", "SSH Connection"):
		return
	if not frappe.db.count("SSH Connection"):
		return
	if CONFIG_KEY in (frappe.conf or {}):
		return
	from frappe.installer import update_site_config

	update_site_config(CONFIG_KEY, 1)
