"""B-10: Agent.allow_chat is enforced on the REST chat endpoints, not only the SSE path.

Pure mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_chat_allow_chat_rest
"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai import chat_api
from huf.ai.agent import access, chat


def _throw(msg, exc=frappe.ValidationError, *a, **k):
	raise exc(msg)


def _agent(allow_chat):
	d = {"allow_chat": allow_chat, "allow_guest": 0}
	return SimpleNamespace(name="Agent A", allow_chat=allow_chat, allow_guest=0, get=lambda k, default=None: d.get(k, default))


class TestAssertAgentAllowsChat(unittest.TestCase):
	def test_disabled_agent_rejected(self):
		with patch.object(access.frappe, "throw", side_effect=_throw), patch.object(access, "_", side_effect=lambda m: m):
			with self.assertRaises(frappe.ValidationError):
				access.assert_agent_allows_chat(_agent(0))

	def test_enabled_agent_passes(self):
		access.assert_agent_allows_chat(_agent(1))


class TestRestEndpointsEnforceAllowChat(unittest.TestCase):
	def _patches(self, agent):
		run = MagicMock(return_value={"conversation_id": "C1"})
		return run, [
			patch.object(chat.frappe, "session", SimpleNamespace(user="u@example.com")),
			patch.object(chat.frappe, "throw", side_effect=_throw),
			patch.object(access.frappe, "throw", side_effect=_throw),
			patch.object(chat, "_", side_effect=lambda m: m),
			patch.object(access, "_", side_effect=lambda m: m),
			patch.object(chat.frappe, "get_doc", return_value=agent),
			patch.object(chat, "assert_agent_access"),
			patch.object(chat, "run_agent_sync", run),
			patch.object(chat, "ConversationManager"),
			patch.object(chat.frappe, "log_error"),
		]

	def _enter(self, patches):
		for p in patches:
			p.start()
			self.addCleanup(p.stop)

	def test_new_conversation_rejected_when_chat_disabled(self):
		run, ps = self._patches(_agent(0))
		self._enter(ps)
		with self.assertRaises(frappe.ValidationError):
			chat.new_conversation(agent="Agent A", message="hi")
		run.assert_not_called()
		chat.ConversationManager.assert_not_called()

	def test_send_message_to_conversation_rejected_when_chat_disabled(self):
		conv = SimpleNamespace(name="C1", is_active=1, agent="Agent A", model=None, channel="Chat")
		agent = _agent(0)
		run, ps = self._patches(agent)
		self._enter(ps)
		chat.frappe.get_doc.side_effect = lambda dt=None, *a, **k: conv if dt == "Agent Conversation" else agent
		with self.assertRaises(frappe.ValidationError):
			chat.send_message_to_conversation(conversation="C1", message="hi")
		run.assert_not_called()

	def test_send_message_to_conversation_allowed_when_chat_enabled(self):
		conv = SimpleNamespace(name="C1", is_active=1, agent="Agent A", model="M", channel="Chat")
		agent = _agent(1)
		run, ps = self._patches(agent)
		self._enter(ps)
		chat.frappe.get_doc.side_effect = lambda dt=None, *a, **k: conv if dt == "Agent Conversation" else agent
		with patch.object(chat.frappe, "db", MagicMock(**{"get_value.return_value": "x"})), \
			patch.object(chat, "_stored_conversation_model", return_value=None):
			chat.send_message_to_conversation(conversation="C1", message="hi")
		run.assert_called_once()

	def test_run_agent_sync_chat_rejected_when_chat_disabled(self):
		agent = _agent(0)
		run = MagicMock()
		with patch.object(chat_api.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(chat_api.frappe, "get_doc", return_value=agent), \
			patch.object(chat_api.frappe, "throw", side_effect=_throw), \
			patch.object(access.frappe, "throw", side_effect=_throw), \
			patch.object(access, "_", side_effect=lambda m: m), \
			patch.object(chat_api, "_", side_effect=lambda m: m), \
			patch.object(chat_api, "assert_agent_access"), \
			patch.object(chat_api, "run_agent_sync", run):
			with self.assertRaises(frappe.ValidationError):
				chat_api.run_agent_sync_chat.__wrapped__(agent_name="Agent A", prompt="hi") if hasattr(chat_api.run_agent_sync_chat, "__wrapped__") else chat_api.run_agent_sync_chat(agent_name="Agent A", prompt="hi")
		run.assert_not_called()
