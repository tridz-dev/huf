# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class HUFPluginItem(Document):
	"""A record created by a plugin, tracked so uninstall can remove it cleanly."""

	pass
