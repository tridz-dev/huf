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
	"""``doc.insert(ignore_permissions=True)``, retried once on a tabSeries 1020 snapshot conflict.

	Commits first: MariaDB's snapshot isolation answers 1020 for any row another connection changed since this
	transaction's snapshot, and the failed statement aborts the whole transaction, so fixtures created earlier in
	``setUp`` would vanish. Committing them and taking a fresh snapshot right before the insert closes that window;
	the retry then also finds them still there.
	"""
	frappe.db.commit()  # nosemgrep -- test fixture: persist earlier fixtures, fresh snapshot before the series row is locked
	try:
		return doc.insert(ignore_permissions=True)
	except frappe.QueryDeadlockError as exc:
		if not _is_1020(exc):
			raise
		frappe.db.commit()  # nosemgrep -- test fixture: refresh the snapshot, then retry exactly once
		return doc.insert(ignore_permissions=True)


def delete_doc_retrying_1020(doctype, name):
	"""``frappe.delete_doc(force=True)`` for fixture cleanup, retried once on a MariaDB 1020 snapshot conflict.

	The cleanup of a source runs ``DELETE FROM `tabKnowledge Input` WHERE knowledge_source = ...``; while a worker on
	the same site is still indexing other rows of that table the statement fails with 1020. The conflict aborts the
	whole transaction, so the fixture rows the test created are gone and the retry finds nothing left to delete.
	"""
	try:
		return frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
	except frappe.QueryDeadlockError as exc:
		if not _is_1020(exc):
			raise
		frappe.db.rollback()  # nosemgrep -- test fixture cleanup: start a clean transaction, then retry exactly once
		return frappe.delete_doc(doctype, name, force=True, ignore_permissions=True, ignore_missing=True)
