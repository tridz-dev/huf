# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class HUFPlugin(Document):
	"""Registry record of an installed HUF plugin (see huf.ai.plugins.lifecycle).

	Rows are created and changed by the lifecycle module, not hand-authored.
	"""

	pass
