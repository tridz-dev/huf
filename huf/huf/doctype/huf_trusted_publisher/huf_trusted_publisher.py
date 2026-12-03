# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from frappe.model.document import Document

from huf.ai.plugins.signing import public_key_from_b64

_PUBLISHER_ID_RE = re.compile(r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)*$")
STATUS_ACTIVE = "Active"


class HufTrustedPublisher(Document):
	def validate(self):
		self._validate_publisher_id()
		self._validate_public_key()

	def _validate_publisher_id(self):
		if not _PUBLISHER_ID_RE.match(self.publisher_id or ""):
			frappe.throw(_("Publisher ID must be lowercase dotted segments, e.g. com.acme"))

	def _validate_public_key(self):
		self.public_key = (self.public_key or "").strip()
		if public_key_from_b64(self.public_key) is None:
			frappe.throw(_("Public key must be a base64 encoded raw 32-byte Ed25519 public key"))


def get_trusted_public_key(publisher_id: str) -> str | None:
	"""Return the base64 public key of an Active publisher, else None.

	Revoked or unknown publishers yield None, so their signatures never verify.
	"""
	if not publisher_id:
		return None
	row = frappe.db.get_value(
		"Huf Trusted Publisher",
		publisher_id,
		["status", "public_key"],
		as_dict=True,
	)
	if not row or row.status != STATUS_ACTIVE:
		return None
	return row.public_key
