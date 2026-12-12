# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Huf Device Login: one pending/approved CLI device-code login request.

Only SHA-256 hashes of the device code and the user code are stored (both are
high-entropy, short-lived random values). The raw API key is never stored: it
is minted when the CLI polls after approval and returned exactly once.
"""

import hashlib

import frappe
from frappe.model.document import Document
from frappe.utils import add_to_date, now_datetime

# Terminal rows are kept this long (for audit) after they expire, then purged.
RETENTION_HOURS = 24


def hash_code(code: str) -> str:
	return hashlib.sha256((code or "").encode("utf-8")).hexdigest()


class HufDeviceLogin(Document):
	pass


def purge_expired() -> int:
	"""Scheduler: delete device-login rows that expired more than RETENTION_HOURS ago."""
	cutoff = add_to_date(now_datetime(), hours=-RETENTION_HOURS)
	names = frappe.get_all("Huf Device Login", filters={"expires_at": ["<", cutoff]}, pluck="name")
	for name in names:
		frappe.delete_doc("Huf Device Login", name, ignore_permissions=True, force=True)
	return len(names)
