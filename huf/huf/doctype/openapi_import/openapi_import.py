# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import json
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.model.document import Document


class OpenAPIImport(Document):
	def validate(self):
		parsed = urlparse((self.base_url or "").strip())
		if parsed.scheme not in ("http", "https") or not parsed.hostname:
			frappe.throw(_("Base URL must be an http:// or https:// URL with a host"))
		if self.snapshot:
			try:
				json.loads(self.snapshot)
			except ValueError:
				frappe.throw(_("Snapshot must be valid JSON"))
