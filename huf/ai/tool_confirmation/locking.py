"""Row locking and visibility helpers for deciding an Agent Tool Confirmation."""

from __future__ import annotations

import time

import frappe

from huf.ai.tool_confirmation.errors import AlreadyDecided


def _doctype() -> str:
	from huf.ai.tool_confirmation import DOCTYPE

	return DOCTYPE


def _lock_for_decide(id):
	"""Lock the confirmation row for a decision, surviving a snapshot conflict.

	Contract: a concurrent cancel/decide that committed after this request's snapshot makes MariaDB raise
	1020 "record has changed since last read" (QueryDeadlockError). Nothing of ours was written yet, so we
	rollback() - which discards the WHOLE request transaction, not just this read - and re-read once in a fresh
	transaction. If the row conflicts a second time in a row we do not retry again: the row is being decided
	concurrently, so the caller gets AlreadyDecided (a clean 409-style result) rather than a raw database error.
	"""
	try:
		return frappe.get_doc(_doctype(), id, for_update=True)
	except frappe.QueryDeadlockError:
		frappe.db.rollback()
	except frappe.QueryTimeoutError:
		# Lock wait timeout: the run that parked the card still holds the row. Wait, then re-read (up to 3 tries).
		return _lock_after_timeout(id)
	try:
		return frappe.get_doc(_doctype(), id, for_update=True)
	except frappe.QueryDeadlockError:
		frappe.db.rollback()
		raise AlreadyDecided(f"{id} was decided concurrently")
	except frappe.QueryTimeoutError:
		return _lock_after_timeout(id)


def _lock_after_timeout(id, attempts=2, pause=1.0):
	for attempt in range(attempts):
		frappe.db.rollback()
		time.sleep(pause)
		try:
			return frappe.get_doc(_doctype(), id, for_update=True)
		except frappe.QueryTimeoutError:
			if attempt == attempts - 1:
				frappe.db.rollback()
				raise
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			raise AlreadyDecided(f"{id} was decided concurrently")


def _row_visible(id, attempts=3, pause=0.4) -> bool:
	"""The card is published while the run that parked it may not have committed yet, so a decision that
	arrives within a moment of the card can miss the row. Wait briefly (fresh snapshot each time) before 404."""
	if not isinstance(id, str) or not id or len(id) > 140 or any(c.isspace() for c in id):
		return False  # not a possible row name: nothing to wait for (at most ~0.8s otherwise)
	for attempt in range(attempts):
		if frappe.db.exists(_doctype(), id):
			return True
		if attempt < attempts - 1:
			frappe.db.rollback()  # nothing written yet: only ends the read snapshot
			time.sleep(pause)
	return False
