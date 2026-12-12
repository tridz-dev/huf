"""Tests for conversation title autonaming realtime events."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.agent.integration import _emit_conversation_title_updated, generate_conversation_title


class TestConversationTitleAutonaming(unittest.TestCase):
	@patch("huf.ai.agent.integration.frappe.publish_realtime")
	@patch("huf.ai.agent.integration.frappe.db.get_value")
	def test_emit_conversation_title_updated_publishes_event(self, mock_get_value, mock_publish):
		mock_get_value.return_value = "user@example.com"

		_emit_conversation_title_updated("CONV-0001", "Invoice follow-up")

		mock_publish.assert_called_once_with(
			event="conversation:CONV-0001",
			message={
				"type": "conversation_title_updated",
				"conversation_id": "CONV-0001",
				"title": "Invoice follow-up",
			},
			user="user@example.com",
		)

	@patch("huf.ai.agent.integration._emit_conversation_title_updated")
	@patch("huf.ai.agent.integration._run_async_safely")
	@patch("huf.ai.agent.integration.frappe.db.commit")
	@patch("huf.ai.agent.integration.frappe.db.set_value")
	@patch("huf.ai.agent.integration.frappe.get_doc")
	@patch("huf.ai.agent.integration.ConversationManager")
	@patch("huf.ai.agent.integration.frappe.db.get_value")
	def test_generate_conversation_title_emits_realtime_event(
		self,
		mock_get_value,
		mock_conv_manager_cls,
		mock_get_doc,
		mock_set_value,
		mock_commit,
		mock_run_async,
		mock_emit,
	):
		mock_get_value.return_value = "Chat with Demo Agent"
		mock_conv_manager_cls.return_value.get_conversation_history.return_value = [
			{"role": "user", "content": "Help with invoices"}
		]
		mock_get_doc.return_value = MagicMock(provider="OpenAI", model="gpt-4o")
		mock_run_async.return_value = "Invoice help"

		generate_conversation_title("CONV-0001", "Demo Agent")

		mock_set_value.assert_called_once_with("Agent Conversation", "CONV-0001", "title", "Invoice help")
		# one commit to refresh the snapshot before re-reading the title, one to persist it
		self.assertEqual(mock_commit.call_count, 2)
		mock_emit.assert_called_once_with("CONV-0001", "Invoice help")

	@patch("huf.ai.agent.integration._emit_conversation_title_updated")
	@patch("huf.ai.agent.integration.frappe.db.get_value")
	def test_generate_conversation_title_skips_custom_titles(self, mock_get_value, mock_emit):
		mock_get_value.return_value = "Already renamed"

		generate_conversation_title("CONV-0001", "Demo Agent")

		mock_emit.assert_not_called()


class TestHelperJobCallerCheck(unittest.TestCase):
	"""Direct HTTP calls to the whitelisted summarize/title helpers must be the conversation owner."""

	def _call(self, fn, row, allowed, request=True):
		import frappe

		from huf.ai.agent import integration

		with patch.object(integration.frappe.local, "request", object() if request else None, create=True), patch(
			"huf.ai.agent.integration.frappe.db.get_value", return_value=row
		), patch("huf.ai.agent.integration.frappe.has_permission", return_value=allowed):
			if request and not (row and allowed and row.agent == "Demo Agent"):
				with self.assertRaises(frappe.PermissionError):
					fn("CONV-0001", "Demo Agent")
				return False
			return True

	def test_foreign_caller_rejected(self):
		from huf.ai.agent import integration

		row = MagicMock(agent="Demo Agent", owner="victim@example.com")
		for fn in (integration.generate_conversation_title, integration.run_background_summarization):
			self.assertFalse(self._call(fn, row, allowed=False))
			self.assertFalse(self._call(fn, MagicMock(agent="Other Agent"), allowed=True))
			self.assertFalse(self._call(fn, None, allowed=True))

	def test_owner_and_jobs_pass_the_check(self):
		from huf.ai.agent import integration

		row = MagicMock(agent="Demo Agent", owner="me@example.com")
		with patch.object(integration.frappe.local, "request", None, create=True):
			integration._assert_helper_job_caller("CONV-0001", "Demo Agent")  # queued job: no request
		with patch.object(integration.frappe.local, "request", object(), create=True), patch(
			"huf.ai.agent.integration.frappe.db.get_value", return_value=row
		), patch("huf.ai.agent.integration.frappe.has_permission", return_value=True):
			integration._assert_helper_job_caller("CONV-0001", "Demo Agent")
