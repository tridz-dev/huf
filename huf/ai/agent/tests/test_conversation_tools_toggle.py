"""TOOLS-OFF: a conversation with tools_enabled=0 runs as plain chat (no tools sent to the provider).

Mock tests (no site needed) for the enforcement chain:
  conversation flag -> AgentManager._setup_tools builds nothing -> Agent(tools=[])
  -> litellm.run sends no "tools"/"tool_choice" to the completion call.
Plus the whitelisted setter's owner check.

Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_conversation_tools_toggle
"""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import frappe

from huf.ai.agent import chat, integration
from huf.ai.providers import litellm as lp


class TestConversationToolsEnabled(unittest.TestCase):
	def _flag(self, conversation_id, stored):
		with patch.object(integration.frappe, "db", MagicMock(**{"get_value.return_value": stored})):
			return integration.conversation_tools_enabled(conversation_id)

	def test_no_conversation_means_on(self):
		self.assertTrue(self._flag(None, 0))

	def test_unset_means_on(self):
		self.assertTrue(self._flag("C1", None))

	def test_one_means_on_zero_means_off(self):
		self.assertTrue(self._flag("C1", 1))
		self.assertFalse(self._flag("C1", 0))


def _manager(conversation_id="C1"):
	m = integration.AgentManager.__new__(integration.AgentManager)
	m.agent_doc = SimpleNamespace(name="Agent A", agent_name="Agent A", agent_mcp_server=[])
	m.conversation_id = conversation_id
	m.effective_model = "M"
	m.desktop_ctx = None
	m.tools = []
	m.tool_sources = {}
	m.tool_setup_warnings = []
	m.agent_run_id = None
	m.request_text = ""
	return m


class TestSetupToolsHonoursFlag(unittest.TestCase):
	def _setup(self, enabled):
		tool = SimpleNamespace(name="lookup_customer")
		builder = MagicMock(return_value=[tool])
		mcp = MagicMock(return_value=[SimpleNamespace(name="mcp_tool")])
		m = _manager()
		with patch.object(integration, "conversation_tools_enabled", return_value=enabled), \
			patch("huf.ai.sdk_tools.create_agent_tools", builder), \
			patch("huf.ai.mcp_client.create_mcp_tools", mcp), \
			patch.object(m, "_classify_agent_tool_sources", return_value={}):
			m._setup_tools()
		return m, builder, mcp

	def test_off_builds_zero_tools_and_touches_no_builder(self):
		m, builder, mcp = self._setup(False)
		self.assertEqual(m.tools, [])
		self.assertEqual(m.tool_sources, {})
		builder.assert_not_called()
		mcp.assert_not_called()

	def test_on_builds_the_agents_tools(self):
		m, builder, _ = self._setup(True)
		builder.assert_called_once()
		self.assertIn("lookup_customer", [t.name for t in m.tools])


class TestProviderRequestCarriesNoToolsWhenOff(unittest.TestCase):
	"""Drives litellm.run with the completion call mocked and inspects the request kwargs."""

	def _request_kwargs(self, tools):
		captured = {}
		message = SimpleNamespace(content="hello", tool_calls=None, role="assistant")
		response = SimpleNamespace(
			choices=[SimpleNamespace(message=message, finish_reason="stop")],
			usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2),
			model="m",
		)

		async def fake_completion(**kwargs):
			captured.update(kwargs)
			return response

		provider_doc = frappe._dict(
			provider_name="OpenAI", is_local_llm=0, provider_brand="openai", url=None, port=None
		)
		agent_doc = frappe._dict(name="Agent A", prompt_cache_mode="Off", temperature=0.5, top_p=1)
		agent = SimpleNamespace(
			instructions="be brief", tools=tools, model_settings=SimpleNamespace(temperature=0.5, top_p=1),
			max_turns=3,
		)
		tool_stub = lambda dt, *a, **k: provider_doc if dt == "AI Provider" else agent_doc  # noqa: E731
		with patch.object(lp.frappe, "get_doc", side_effect=tool_stub), \
			patch.object(lp.frappe, "log_error"), \
			patch.object(lp.frappe, "cache", return_value=MagicMock(**{"get_value.return_value": None})), \
			patch.object(lp, "_resolve_api_key", return_value="k"), \
			patch.object(lp, "_resolve_api_base", return_value=None), \
			patch.object(lp, "effective_max_turns", return_value=3), \
			patch.object(lp, "_litellm_completion_with_retry", side_effect=fake_completion):
			try:
				asyncio.run(lp.run(agent, "hi", "OpenAI", "gpt-4o-mini", context={"agent_name": "Agent A"}))
			except Exception:
				pass  # post-processing needs a site; the request was already captured
		return captured

	def test_request_has_tools_when_agent_has_tools(self):
		from agents import function_tool

		@function_tool
		def lookup_customer(name: str) -> str:
			"""Look a customer up."""
			return name

		kwargs = self._request_kwargs([lookup_customer])
		self.assertTrue(kwargs, "completion was never called")
		self.assertIn("tools", kwargs)
		self.assertEqual(kwargs.get("tool_choice"), "auto")

	def test_request_has_no_tools_when_agent_tools_empty(self):
		kwargs = self._request_kwargs([])
		self.assertTrue(kwargs, "completion was never called")
		self.assertNotIn("tools", kwargs)
		self.assertNotIn("tool_choice", kwargs)


class TestSetterPermissions(unittest.TestCase):
	def _call(self, user, owner, roles=()):
		conv = MagicMock(owner=owner, agent="Agent A")
		conv.name = "C1"
		with patch.object(chat.frappe, "session", SimpleNamespace(user=user)), \
			patch.object(chat.frappe, "get_roles", return_value=list(roles)), \
			patch.object(chat.frappe, "get_doc", return_value=conv), \
			patch.object(chat, "assert_agent_access"), \
			patch.object(chat, "_", side_effect=lambda m: m):
			return conv, chat.set_conversation_tools_enabled("C1", 0)

	def test_owner_can_turn_tools_off(self):
		conv, res = self._call("me@example.com", "me@example.com")
		conv.db_set.assert_called_once_with("tools_enabled", 0)
		self.assertEqual(res["tools_enabled"], 0)

	def test_other_user_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self._call("other@example.com", "me@example.com")

	def test_string_values_are_parsed(self):
		conv = MagicMock(owner="me@example.com", agent="Agent A")
		conv.name = "C1"
		with patch.object(chat.frappe, "session", SimpleNamespace(user="me@example.com")), \
			patch.object(chat.frappe, "get_roles", return_value=[]), \
			patch.object(chat.frappe, "get_doc", return_value=conv), \
			patch.object(chat, "assert_agent_access"):
			res = chat.set_conversation_tools_enabled("C1", "true")
			self.assertEqual(res["tools_enabled"], 1)
			res = chat.set_conversation_tools_enabled("C1", "0")
			self.assertEqual(res["tools_enabled"], 0)
