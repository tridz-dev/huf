# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Lazy tools end to end: discover, load and call a tool inside ONE run, for native and MCP tools.

Real Agent, tool, MCP Server and conversation rows, the real AgentManager and the real provider loops.
Only the model's replies are scripted, and the MCP network call is faked.

Run with:
	bench --site <site> run-tests --app huf --module huf.ai.tests.test_lazy_tools_same_run
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.agent.integration import AgentManager
from huf.ai.providers import litellm as provider
from huf.ai.providers.tool_context_cap import cap_for_tool
from huf.ai.sdk_tools import create_agent_tools
from huf.ai.tools import lazy_discovery
from huf.testing.factories import (
	make_agent,
	make_ai_provider_and_model,
	make_agent_tool_function,
	make_mcp_server,
)

DISCOVERY = {"list_tool_groups", "search_tools", "describe_tool_group", "load_tools"}
MCP_TOOLS = ("list_issues", "create_issue")


class TestLazyToolsSameRun(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		self.provider, self.model = make_ai_provider_and_model()
		self.native = make_agent_tool_function(
			tool_name=f"get_recipient_{suffix}",
			description="Look up a recipient.",
			types="App Provided",
			function_path="huf.ai.tools.recipient.handle_get_recipient",
			service="contacts",
		)
		self.server = make_mcp_server(server_name=f"Tracker {suffix}")
		self.server.description = "Issue tracker."
		self.server.tool_namespace = "tracker"
		for name in MCP_TOOLS:
			self.server.append(
				"tools",
				{
					"tool_name": name,
					"description": f"{name.replace('_', ' ').capitalize()} in the tracker.",
					"enabled": 1,
					"requires_approval": 0,
					"parameters": json.dumps({"type": "object", "properties": {"title": {"type": "string"}}}),
				},
			)
		self.server.save(ignore_permissions=True)
		self.agent = make_agent(provider=self.provider, model=self.model)
		self.agent.enable_lazy_tools = 1
		self.agent.append("agent_tool", {"tool": self.native.name})
		self.agent.append("agent_mcp_server", {"mcp_server": self.server.name, "enabled": 1})
		self.agent.save(ignore_permissions=True)
		self.conversation = frappe.get_doc(
			{"doctype": "Agent Conversation", "title": suffix, "session_id": suffix, "is_active": 1}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.local.huf_run_tool_allowlist = None
		frappe.set_user("Administrator")
		frappe.db.rollback()

	# -- helpers ----------------------------------------------------------------

	def _manager(self, conversation=True):
		return AgentManager(
			self.agent.name, conversation_id=self.conversation.name if conversation else None
		)

	def _context(self, conversation=True):
		context = {"agent_name": self.agent.name}
		if conversation:
			context["conversation_id"] = self.conversation.name
		return context

	def _discover(self, handler, **kwargs):
		return json.loads(handler(agent_name=self.agent.name, **kwargs))

	def _drive(self, turns, stream=False, conversation=True):
		"""Play scripted model turns; return (tool names offered per model call, tool results by name)."""
		offered, results = [], {}
		script = iter(turns)

		async def fake_completion(**kwargs):
			offered.append([tool["function"]["name"] for tool in kwargs.get("tools") or []])
			for message in kwargs["messages"]:
				if message.get("role") == "tool":
					results[message["name"]] = message["content"]
			calls = [
				SimpleNamespace(
					id=f"call_{len(offered)}_{index}",
					index=index,
					type="function",
					function=SimpleNamespace(name=name, arguments=json.dumps(args)),
				)
				for index, (name, args) in enumerate(next(script))
			]
			body = SimpleNamespace(role="assistant", content=None if calls else "done", tool_calls=calls or None)
			usage = SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)
			choice = SimpleNamespace(message=body, delta=body, finish_reason="tool_calls" if calls else "stop")
			response = SimpleNamespace(choices=[choice], usage=usage, model="m")
			return [response] if stream else response

		async def fake_mcp(**kwargs):
			return {"result": f"ran {kwargs['tool_name']}"}

		async def play():
			agent = self._manager(conversation).create_agent()
			context = self._context(conversation)
			args = (agent, "hi", self.provider, self.model)
			if stream:
				return [chunk async for chunk in provider.run_stream(*args, context=context)]
			return await provider.run(*args, context=context)

		with (
			patch.object(provider, "_litellm_completion_with_retry", side_effect=fake_completion),
			patch.object(provider, "_resolve_api_key", return_value="k"),
			patch("huf.ai.mcp_client.execute_mcp_tool", side_effect=fake_mcp),
		):
			self.outcome = asyncio.run(play())
		self.assertEqual(len(offered), len(turns), self.outcome)
		return offered, results

	# -- deferral and discovery -------------------------------------------------

	def test_mcp_tools_are_deferred_only_for_lazy_agents(self):
		names = {tool.name for tool in self._manager().tools}
		self.assertTrue(DISCOVERY <= names)
		self.assertFalse({"tracker_list_issues", "tracker_create_issue", self.native.tool_name} & names)

		self.agent.enable_lazy_tools = 0
		self.agent.save(ignore_permissions=True)
		names = {tool.name for tool in self._manager().tools}
		self.assertTrue({"tracker_list_issues", "tracker_create_issue", self.native.tool_name} <= names)

	def test_discovery_covers_mcp_tools(self):
		groups = {g["service"]: g for g in self._discover(lazy_discovery.handle_list_tool_groups)}
		group = f"MCP: {self.server.server_name}"
		self.assertEqual(groups[group]["tool_count"], 2)
		self.assertEqual(groups[group]["summary"], "Issue tracker.")

		described = self._discover(lazy_discovery.handle_describe_tool_group, service=group)
		self.assertEqual({t["tool_name"] for t in described}, {"tracker_list_issues", "tracker_create_issue"})

		found = self._discover(lazy_discovery.handle_search_tools, query="create an issue")
		self.assertEqual(found[0]["tool_name"], "tracker_create_issue")

	def test_disabled_mcp_tool_or_server_cannot_be_loaded(self):
		self.server.tools[0].enabled = 0
		self.server.save(ignore_permissions=True)
		loaded = self._discover(
			lazy_discovery.handle_load_tools, tool_names=["tracker_list_issues", "tracker_create_issue"]
		)
		self.assertEqual([t["tool_name"] for t in loaded["accepted"]], ["tracker_create_issue"])
		self.assertEqual(loaded["rejected"], ["tracker_list_issues"])

		self.server.enabled = 0
		self.server.save(ignore_permissions=True)
		loaded = self._discover(lazy_discovery.handle_load_tools, tool_names=["tracker_create_issue"])
		self.assertEqual(loaded["accepted"], [])

	def test_voice_style_caller_gets_every_tool(self):
		names = {tool.name for tool in create_agent_tools(self.agent, load_all_tools=True)}
		self.assertTrue({"tracker_list_issues", self.native.tool_name} <= names)

	def test_allowlisted_tools_need_no_discovery_and_others_stay_hidden(self):
		frappe.local.huf_run_tool_allowlist = ["tracker_list_issues"]
		self.assertEqual([tool.name for tool in self._manager().tools], ["tracker_list_issues"])
		loaded = self._discover(lazy_discovery.handle_load_tools, tool_names=["tracker_create_issue"])
		self.assertEqual(loaded["accepted"], [])

	# -- same-run activation ----------------------------------------------------

	def _assert_load_then_call(self, **options):
		wanted = [self.native.tool_name, "tracker_create_issue"]
		offered, results = self._drive(
			[
				[("load_tools", {"tool_names": wanted})],
				[("tracker_create_issue", {"title": "x"}), (self.native.tool_name, {})],
				[],
			],
			**options,
		)
		self.assertFalse(set(wanted) & set(offered[0]))
		self.assertEqual(offered[1][: len(offered[0])], offered[0])  # earlier schemas keep their place
		self.assertEqual(set(offered[1]) - set(offered[0]), set(wanted))  # nothing else is unlocked
		self.assertIn("ran create_issue", results["tracker_create_issue"])
		self.assertNotIn("not available", results[self.native.tool_name])

	def test_loaded_tools_are_callable_in_the_same_run(self):
		self._assert_load_then_call()

	def test_loaded_tools_are_callable_in_the_same_streaming_run(self):
		self._assert_load_then_call(stream=True)

	def test_works_without_a_conversation(self):
		self._assert_load_then_call(conversation=False)

	def test_load_and_call_in_one_model_turn(self):
		_, results = self._drive(
			[
				[("load_tools", {"tool_names": ["tracker_list_issues"]}), ("tracker_list_issues", {})],
				[],
			]
		)
		self.assertIn("ran list_issues", results["tracker_list_issues"])

	def test_loaded_tools_stay_loaded_for_the_next_run(self):
		self._drive([[("load_tools", {"tool_names": ["tracker_list_issues"]})], []])
		names = {tool.name for tool in self._manager().tools}
		self.assertIn("tracker_list_issues", names)
		self.assertNotIn("tracker_create_issue", names)

	def test_rejected_name_adds_nothing(self):
		offered, results = self._drive(
			[[("load_tools", {"tool_names": ["delete_everything"]})], [("delete_everything", {})], []]
		)
		self.assertEqual(offered[0], offered[1])
		self.assertIn("not", results["delete_everything"].lower())

	def test_approval_still_applies_to_a_tool_loaded_mid_run(self):
		self.server.tools[1].requires_approval = 1
		self.server.save(ignore_permissions=True)
		for stream in (False, True):
			with self.subTest(stream=stream):
				_, results = self._drive(
					[
						[("load_tools", {"tool_names": ["tracker_create_issue"]})],
						[("tracker_create_issue", {"title": "x"})],
						[],
					],
					stream=stream,
				)
				self.assertNotIn("ran create_issue", results["tracker_create_issue"])
				self.assertIn("approv", results["tracker_create_issue"].lower())

	def test_role_restricted_tool_cannot_be_loaded_mid_run(self):
		self.native.required_roles = "System Manager"
		self.native.save(ignore_permissions=True)
		name = self.native.tool_name
		with patch("huf.ai.tools.registry.frappe.get_roles", return_value=["All"]):
			frappe.session.user = "someone@example.com"
			try:
				loaded = self._discover(lazy_discovery.handle_load_tools, tool_names=[name])
				built = {tool.name for tool in create_agent_tools(self.agent, lazy_loaded_names={name})}
			finally:
				frappe.session.user = "Administrator"
		self.assertEqual(loaded["rejected"], [name])
		self.assertNotIn(name, built)  # naming it is not enough: the build checks permission again

	def test_large_schemas_are_not_cut_off(self):
		for row in self.server.tools:
			row.description = "d" * 1500
			row.parameters = json.dumps(
				{"type": "object", "properties": {f"field_{i}": {"type": "string"} for i in range(60)}}
			)
		self.server.save(ignore_permissions=True)
		_, results = self._drive(
			[[("load_tools", {"tool_names": ["tracker_list_issues", "tracker_create_issue"]})], []]
		)
		self.assertEqual(len(json.loads(results["load_tools"])["accepted"]), 2)
		self.assertGreater(len(results["load_tools"]), 2000)
		self.assertEqual(cap_for_tool(None, "some_other_tool", 2000), 2000)
