"""B-14: the scheduler purge honours trash retention for agents on the default allow_trash policy.

Pure mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_purge_trashed_conversations
"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.agent import chat

NOW = datetime(2026, 12, 12, 12, 0, 0)


def _conv(name, days_ago, agent="Agent A"):
	return SimpleNamespace(name=name, agent=agent, trashed_at=NOW - timedelta(days=days_ago))


class TestPurgeTrashedConversations(unittest.TestCase):
	def _purge(self, conversations, retention, policy="allow_trash"):
		db = MagicMock()
		db.get_value.side_effect = lambda dt, name, field=None, *a, **k: (
			retention if field == "trash_retention_days" else policy
		)
		with patch.object(chat.frappe, "get_all", return_value=conversations), \
			patch.object(chat.frappe, "db", db), \
			patch.object(chat.frappe, "utils", SimpleNamespace(now_datetime=lambda: NOW)), \
			patch.object(chat.frappe, "log_error"), \
			patch("huf.ai.agent.chat_guards.lifecycle.orphan_conversation_links"), \
			patch.object(chat.frappe, "delete_doc") as delete_doc:
			chat.purge_trashed_conversations()
		return [c.args[1] for c in delete_doc.call_args_list]

	def test_default_allow_trash_agent_is_purged_after_retention(self):
		deleted = self._purge([_conv("OLD", 31), _conv("NEW", 5)], retention=30)
		self.assertEqual(deleted, ["OLD"])

	def test_retention_never_keeps_everything(self):
		self.assertEqual(self._purge([_conv("OLD", 400)], retention=-1), [])

	def test_missing_retention_uses_default_days(self):
		self.assertEqual(self._purge([_conv("OLD", 31), _conv("NEW", 5)], retention=None), ["OLD"])

	def test_zero_retention_purges_immediately(self):
		self.assertEqual(self._purge([_conv("NOW", 0)], retention=0), ["NOW"])

	def test_user_hard_delete_still_requires_allow_delete(self):
		conv = SimpleNamespace(name="C", owner="u@example.com", agent="Agent A")
		with patch.object(chat.frappe, "get_doc", return_value=conv), \
			patch.object(chat.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(chat.frappe, "db", MagicMock(**{"get_value.return_value": "allow_trash"})), \
			patch.object(chat, "_", side_effect=lambda m: m), \
			patch.object(chat.frappe, "delete_doc") as delete_doc:
			with self.assertRaises(chat.frappe.PermissionError):
				chat.hard_delete_conversation("C")
		delete_doc.assert_not_called()
