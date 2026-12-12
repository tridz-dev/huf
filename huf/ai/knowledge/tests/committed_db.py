"""Run committed setup/teardown writes in tests on a fresh transaction.

MariaDB 11.8 here runs with innodb_snapshot_isolation=1: a transaction that has read a table keeps its
snapshot, and a later write to a row another connection changed in the meantime fails with error 1020
("Record has changed since last read"). Tests that delete rows and commit must therefore end the old
snapshot first (rollback), then write, then commit, and retry once or twice if a writer still races them.
"""

import frappe

_SNAPSHOT_CONFLICT = 1020
_ATTEMPTS = 3


def run_committed(write):
	"""Call ``write()`` on a fresh transaction, commit, and retry on a snapshot conflict."""
	for attempt in range(_ATTEMPTS):
		frappe.db.rollback()
		try:
			result = write()
			frappe.db.commit()
		except Exception as exc:
			conflict = bool(exc.args) and exc.args[0] == _SNAPSHOT_CONFLICT
			if not conflict or attempt == _ATTEMPTS - 1:
				raise
		else:
			return result
	return None


def delete_committed(doctype, filters):
	"""Delete matching rows and commit, safe against a stale snapshot."""
	return run_committed(lambda: frappe.db.delete(doctype, filters))
