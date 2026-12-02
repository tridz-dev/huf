# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class HUFPlugin(Document):
	"""Registry record of an installed HUF plugin (see huf.ai.plugins.lifecycle).

	Rows are created and changed by the lifecycle module, not hand-authored.
	"""

	def validate(self):
		from huf.ai.plugins import boundary

		derived = boundary.trust_level_for(self.source, self.source_app)
		if not self.trust_level:
			self.trust_level = derived
		elif self.trust_level != derived and boundary.is_declarative(derived):
			# A non-app source can never be promoted out of the restricted boundary.
			frappe.throw(
				_("Plugins from source '{0}' must be Declarative").format(self.source), boundary.BoundaryViolation
			)
		elif self.trust_level != derived:
			self.trust_level = derived
