"""committed_db: writes run on a fresh transaction and survive a MariaDB snapshot conflict (error 1020)."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.knowledge.tests import committed_db


class _Conflict(Exception):
	def __init__(self):
		super().__init__(1020, "Record has changed since last read in table 'tabKnowledge Source'")


class TestCommittedDb(unittest.TestCase):
	def _db(self):
		fake = MagicMock()
		return patch.object(committed_db, "frappe", fake), fake

	def test_rollback_comes_before_write_and_commit_after(self):
		p, fake = self._db()
		with p:
			committed_db.delete_committed("Knowledge Source", {"name": "x"})
		names = [c[0] for c in fake.db.method_calls]
		self.assertEqual(names, ["rollback", "delete", "commit"])

	def test_retries_a_snapshot_conflict_then_succeeds(self):
		p, fake = self._db()
		fake.db.delete.side_effect = [_Conflict(), None]
		with p:
			committed_db.delete_committed("Knowledge Source", {"name": "x"})
		self.assertEqual(fake.db.delete.call_count, 2)
		self.assertEqual(fake.db.rollback.call_count, 2)  # a fresh snapshot for every attempt
		fake.db.commit.assert_called_once()

	def test_gives_up_after_three_conflicts(self):
		p, fake = self._db()
		fake.db.delete.side_effect = _Conflict()
		with p, self.assertRaises(_Conflict):
			committed_db.delete_committed("Knowledge Source", {"name": "x"})
		self.assertEqual(fake.db.delete.call_count, 3)
		fake.db.commit.assert_not_called()

	def test_other_errors_are_not_retried(self):
		p, fake = self._db()
		fake.db.delete.side_effect = ValueError("boom")
		with p, self.assertRaises(ValueError):
			committed_db.delete_committed("Knowledge Source", {"name": "x"})
		self.assertEqual(fake.db.delete.call_count, 1)
