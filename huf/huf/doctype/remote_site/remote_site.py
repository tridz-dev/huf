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
