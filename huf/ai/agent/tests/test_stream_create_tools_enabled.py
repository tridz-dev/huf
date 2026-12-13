"""T-309: the SSE stream path accepts ``tools_enabled`` when it creates a new conversation.

Request param: ``tools_enabled`` (0/false/no/off = tools off; absent or anything else = on),
honoured only together with ``create_new``. It is written to the new conversation before the
run is built, so the very first run has zero tools. Follow-ups never touch the flag.

In-process mock tests (no site needed).
Run: bench --site <site> run-tests --app huf --module huf.ai.agent.tests.test_stream_create_tools_enabled
"""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.agent import integration
from huf.ai.agent.stream_renderer import AgentStreamRenderer


def _render_and_capture(form, body=None, method="POST"):
	"""Drive the renderer to run_agent_stream and return the kwargs it was called with."""
	renderer = AgentStreamRenderer.__new__(AgentStreamRenderer)
	renderer.path = "huf/stream/A"
	renderer.http_status_code = 200
	captured = {}

	async def fake_stream(**kwargs):
		captured.update(kwargs)
		yield {"type": "complete"}

	agent_doc = MagicMock(model="M", provider="P", run_immediately=1)
	request = MagicMock(method=method)
	request.get_json.return_value = body or {}
	with patch("huf.ai.agent.stream_renderer.frappe.form_dict", dict(form)), \
		patch("huf.ai.agent.stream_renderer.frappe.request", request), \
		patch("huf.ai.agent.stream_renderer.frappe.get_doc", return_value=agent_doc), \
		patch("huf.ai.agent.stream_renderer.frappe.has_permission", return_value=True), \
		patch("huf.ai.agent.stream_renderer.frappe.session", SimpleNamespace(user="u@x.com")), \
		patch("huf.ai.agent.stream_renderer.frappe.db", MagicMock()), \
		patch("huf.ai.agent.chat_guards.model_override.is_model_override_allowed", return_value=True), \
		patch("huf.ai.agent.stream_renderer._has_queued_runs", return_value=False), \
		patch("huf.ai.agent.stream_renderer.run_agent_stream", fake_stream):
		resp = renderer._render_agent_stream("A")
		b"".join(c if isinstance(c, bytes) else c.encode() for c in resp.response)
	return captured


class TestRendererParam(unittest.TestCase):
	def test_default_is_on(self):
		self.assertTrue(_render_and_capture({"prompt": "hi", "create_new": "1"})["tools_enabled"])

	def test_off_values_on_create(self):
		for v in ("0", "false", "False", "off", 0, False):
			with self.subTest(v=v):
				kw = _render_and_capture({"prompt": "hi", "create_new": "1", "tools_enabled": v})
				self.assertFalse(kw["tools_enabled"])

	def test_empty_string_is_unset_default_on(self):
		kw = _render_and_capture({"prompt": "hi", "create_new": "1", "tools_enabled": ""})
		self.assertTrue(kw["tools_enabled"])

	def test_json_body_zero(self):
		kw = _render_and_capture({"prompt": "hi", "create_new": "1"}, body={"tools_enabled": 0})
		self.assertFalse(kw["tools_enabled"])

	def test_on_values(self):
		for v in ("1", "true"):
			kw = _render_and_capture({"prompt": "hi", "create_new": "1", "tools_enabled": v})
			self.assertTrue(kw["tools_enabled"])

	def test_ignored_without_create_new(self):
		# an existing conversation can only be changed through the owner-checked setter
		kw = _render_and_capture({"prompt": "hi", "conversation_id": "C1", "tools_enabled": "0"})
		self.assertTrue(kw["tools_enabled"])


class _Stop(Exception):
	pass


def _drive_impl(*, create_new, tools_enabled, conversation_id=None, store=None):
	"""Run the stream impl up to AgentManager construction; return (set_value calls, manager kwargs seen)."""
	store = store if store is not None else {}
	conv = SimpleNamespace(name="C-new", model=None)
	cm = MagicMock()
	cm.create_new_conversation.return_value = conv
	cm.get_or_create_conversation.return_value = SimpleNamespace(name=conversation_id or "C-old", model=None)
	agent_doc = MagicMock(disabled=0, allow_chat=1, persist_conversation=1, context_strategy=None,
		history_limit=5)
	agent_doc.get.return_value = "Local"
	set_calls = []
	db = MagicMock()
	db.set_value.side_effect = lambda dt, name, field, value=None, *a, **k: set_calls.append((name, field, value))
	seen = {}

	def fake_manager(*a, **k):
		seen["tools_flag_at_build"] = integration.conversation_tools_enabled
		raise _Stop()

	async def go():
		async for _ in integration._run_agent_stream_impl(
			agent_name="A", prompt="hi", create_new=create_new, conversation_id=conversation_id,
			tools_enabled=tools_enabled,
		):
			pass

	with patch.object(integration.frappe, "get_doc", return_value=agent_doc), \
		patch.object(integration.frappe, "db", db), \
		patch.object(integration.frappe, "session", SimpleNamespace(user="u@x.com")), \
		patch.object(integration.frappe, "log_error"), \
		patch.object(integration, "assert_agent_access"), \
		patch.object(integration, "has_agent_run_capability", return_value=True), \
		patch.object(integration, "RunBudget") as rb, \
		patch.object(integration, "set_current_budget"), \
		patch.object(integration, "ConversationManager", return_value=cm), \
		patch.object(integration, "_resolve_effective_model", return_value=("P", "M", "M")), \
		patch.object(integration, "AgentManager", side_effect=fake_manager):
		rb.from_agent.return_value = MagicMock(spend_cap_usd=0)
		try:
			asyncio.run(go())
		except _Stop:
			pass
	return set_calls, seen


class TestImplSetsFlagBeforeRunBuilt(unittest.TestCase):
	def test_tools_off_written_to_new_conversation(self):
		calls, _ = _drive_impl(create_new=True, tools_enabled=False)
		self.assertIn(("C-new", "tools_enabled", 0), calls)

	def test_default_leaves_field_untouched(self):
		calls, _ = _drive_impl(create_new=True, tools_enabled=True)
		self.assertFalse([c for c in calls if c[1] == "tools_enabled"])

	def test_follow_up_never_writes_flag(self):
		calls, _ = _drive_impl(create_new=False, tools_enabled=True, conversation_id="C-old")
		self.assertFalse([c for c in calls if c[1] == "tools_enabled"])


class TestToolsOffHoldsAcrossFollowUp(unittest.TestCase):
	"""First message creates the chat tools-off over SSE; a follow-up without the param keeps zero tools."""

	def test_follow_up_still_has_no_tools(self):
		store = {}
		# message 1: create with tools off
		calls, _ = _drive_impl(create_new=True, tools_enabled=False)
		for name, field, value in calls:
			if field == "tools_enabled":
				store[name] = value
		self.assertEqual(store, {"C-new": 0})
		# message 2 on the same conversation: no param, not create_new -> no write
		calls2, _ = _drive_impl(create_new=False, tools_enabled=True, conversation_id="C-new")
		self.assertFalse([c for c in calls2 if c[1] == "tools_enabled"])

		# both runs build tools from the stored flag
		for _turn in (1, 2):
			m = integration.AgentManager.__new__(integration.AgentManager)
			m.agent_doc = SimpleNamespace(name="A", agent_name="A", agent_mcp_server=[])
			m.conversation_id = "C-new"
			m.effective_model = "M"
			m.desktop_ctx = None
			m.tools = []
			m.tool_sources = {}
			m.tool_setup_warnings = []
			builder = MagicMock(return_value=[SimpleNamespace(name="t")])
			db = MagicMock(**{"get_value.side_effect": lambda dt, n, f: store.get(n)})
			with patch.object(integration.frappe, "db", db), \
				patch("huf.ai.sdk_tools.create_agent_tools", builder):
				m._setup_tools()
			self.assertEqual(m.tools, [])
			builder.assert_not_called()


if __name__ == "__main__":
	unittest.main()
