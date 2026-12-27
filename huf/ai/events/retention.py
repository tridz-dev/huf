# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Delete events older than the retention window (daily scheduler job)."""

from __future__ import annotations

import frappe

from huf.ai.events.emit import DOCTYPE

DEFAULT_DAYS = 30
CONF = "huf_events_retention_days"


def purge_expired() -> int:
	"""Delete events older than ``huf_events_retention_days`` (default 30). ``0`` keeps everything. Returns rows deleted."""
	from huf.ai.channels.sent_copy import log as sent_copies

	sent_copies.purge_expired()  # the sandbox sent-message copies have their own window
	days = int(frappe.conf.get(CONF) if frappe.conf.get(CONF) is not None else DEFAULT_DAYS)
	if days <= 0:
		return 0
	cutoff = frappe.utils.add_to_date(frappe.utils.now_datetime(), days=-days)
	count = frappe.db.count(DOCTYPE, {"creation": ["<", cutoff]})
	if count:
		frappe.db.delete(DOCTYPE, {"creation": ["<", cutoff]})
	return count
