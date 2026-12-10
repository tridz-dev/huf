# Copyright (c) 2026, Tridz Technologies Pvt Ltd
# For license information, please see license.txt

"""Test-side helper for the intermittent ``tabSeries`` MariaDB 1020 in fixture inserts.

Integration Settings (``format:{service}-{####}``) and Knowledge Ingestion
(``format:ING-{#####}``) name themselves from a ``{#...#}`` token with no prefix, so every such
document on the site shares ONE ``tabSeries`` row (``name = ''``). ``SELECT ... FOR UPDATE`` on that row
raises ``QueryDeadlockError (1020, 'Record has changed since last read in table tabSeries')`` when another
process (a parallel test module or a worker on the same site) bumped it after this transaction took its
REPEATABLE READ snapshot. A retry in the same transaction would hit the same stale snapshot, so the retry
commits first (statement failed, transaction still valid) to take a fresh one.

Use it only on the named fixture inserts; it is not a blanket retry and never touches product code.
"""

import frappe


def _is_1020(exc: BaseException) -> bool:
	cause = exc.__cause__ or exc
	return bool(getattr(cause, "args", None)) and cause.args[0] == 1020


def insert_retrying_series_1020(doc):
	"""``doc.insert(ignore_permissions=True)``, retried once on a tabSeries 1020 snapshot conflict."""
	try:
		return doc.insert(ignore_permissions=True)
	except frappe.QueryDeadlockError as exc:
		if not _is_1020(exc):
			raise
		frappe.db.commit()  # nosemgrep -- test fixture: refresh the snapshot, then retry exactly once
		return doc.insert(ignore_permissions=True)
