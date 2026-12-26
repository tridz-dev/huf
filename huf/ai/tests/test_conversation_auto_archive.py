"""Agent.auto_archive_after_days scheduler job. Mock-based, no DB rows."""

import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from huf.ai.agent.chat_guards import lifecycle


class TestAutoArchive(unittest.TestCase):
	def _run(self, agents, batches, batch_size=2):
		fake = MagicMock()
		fake.get_all.side_effect = [agents, *batches]
		fake.utils.now_datetime.return_value = "NOW"
		fake.utils.add_days.side_effect = lambda d, n: f"{d}{n}"
		with patch.object(lifecycle, "frappe", fake):
			count = lifecycle.auto_archive_inactive_conversations(batch_size=batch_size)
		return count, fake

	def test_archives_in_batches_and_never_deletes(self):
		agents = [NS(name="A", auto_archive_after_days=7, conversation_retention_policy="allow_trash")]
		count, fake = self._run(agents, [["c1", "c2"], ["c3"]])
		self.assertEqual(count, 3)
		self.assertEqual(fake.db.set_value.call_count, 2)
		filters = fake.get_all.call_args_list[1].kwargs["filters"]
		self.assertEqual(filters, {"agent": "A", "status": "Active", "last_activity": ["<", "NOW-7"]})
		self.assertEqual(fake.db.set_value.call_args.args[2], {"status": "Archived", "archived_at": "NOW"})
		fake.delete_doc.assert_not_called()

	def test_skips_agent_whose_policy_forbids_archive(self):
		agents = [NS(name="A", auto_archive_after_days=7, conversation_retention_policy="allow_hide")]
		count, fake = self._run(agents, [])
		self.assertEqual(count, 0)
		fake.db.set_value.assert_not_called()

	def test_only_positive_days_queried(self):
		_count, fake = self._run([], [])
		self.assertEqual(fake.get_all.call_args.kwargs["filters"], {"auto_archive_after_days": [">", 0]})
