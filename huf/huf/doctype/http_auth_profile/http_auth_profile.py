# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

SCHEMES = ("API Key Header", "API Key Query", "Bearer", "Basic", "Custom Headers")


class HTTPAuthProfile(Document):
	def validate(self):
		self.validate_base_url_origin()
		self.validate_scheme_fields()
		self.validate_extra_headers()

	def validate_base_url_origin(self):
		from urllib.parse import urlparse

		raw = (self.base_url_origin or "").strip()
		parsed = urlparse(raw)
		if parsed.scheme not in ("http", "https") or not parsed.hostname:
			frappe.throw(_("Base URL Origin must be an http:// or https:// URL with a host"))
		if (
			parsed.path not in ("", "/")
			or parsed.query
			or parsed.fragment
			or parsed.username
			or parsed.password
		):
			frappe.throw(
				_(
					"Base URL Origin must be an origin only (scheme, host and port), without path or credentials"
				)
			)
		self.base_url_origin = "{}://{}{}".format(
			parsed.scheme, parsed.hostname, f":{parsed.port}" if parsed.port else ""
		)

	def validate_scheme_fields(self):
		if self.scheme not in SCHEMES:
			frappe.throw(_("Unknown scheme {0}").format(self.scheme))
		if self.scheme == "API Key Header" and not (self.header_name or "").strip():
			frappe.throw(_("Header Name is required for the API Key Header scheme"))
		if self.scheme == "API Key Query" and not (self.query_param_name or "").strip():
			frappe.throw(_("Query Parameter Name is required for the API Key Query scheme"))
		if self.scheme == "Basic" and not (self.username or "").strip():
			frappe.throw(_("Username is required for the Basic scheme"))
		if self.scheme != "Custom Headers" and not self._has_secret():
			frappe.throw(_("Secret is required for the {0} scheme").format(self.scheme))
		if self.scheme == "Custom Headers" and not self.extra_headers:
			frappe.throw(_("Add at least one extra header for the Custom Headers scheme"))

	def _has_secret(self):
		if self.is_new():
			return bool(self.secret)
		return bool(self.get_password("secret", raise_exception=False))

	def validate_extra_headers(self):
		for row in self.extra_headers or []:
			key = row.key or ""
			value = row.value or ""
			if not key or any(c in key for c in "\r\n:"):
				frappe.throw(_("Invalid extra header name: {0}").format(key))
			if "\r" in value or "\n" in value:
				frappe.throw(_("Extra header value for '{0}' contains invalid characters").format(key))
