# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""An API key limited to selected agents limits the agents those agents start, too.

The key's request goes through the v1 router. The sub-agent calls that follow happen as on a
worker: without the request, with only the ids of the run. Model and enqueue calls are replaced.
``HUF_TEST_SITE=<site> python -m pytest huf/ai/external/tests/test_sub_agent_restriction.py``
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import set_request

from huf.ai.agent.integration import run_agent_sync
from huf.ai.external.tests.test_agent_tools import AGENT, SECOND, USER, AgentToolsCase, _uid
from huf.ai.handlers import agent_runner
from huf.ai.sdk_tools import create_function_tool
from huf.ai.tools.hub import delegate
from huf.api.v1.context import AuthMode, RequestContext
from huf.api.v1.errors import AuthorizationError
from huf.api.v1.router import ApiV1Router
from huf.api.v1.scopes import require_agent_allowed

CALL = {"agent": AGENT, "input": "hi"}


def _selected(*agents):
	return {"mode": "selected", "agents": list(agents)}


class TestSubAgentRestriction(AgentToolsCase):
	def setUp(self):
		super().setUp()
		# Starting a run is limited to 20 a minute for each user, and all these tests share that counter.
		frappe.cache.delete_keys("rl:")
		self.sub_enqueue = self._start(patch.object(agent_runner, "enqueue"))
		self.sub_enqueue.return_value = SimpleNamespace(id="job")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))

	def _context(self, restriction):
		return RequestContext(
			user=_uid(USER),
			auth_mode=AuthMode.API_KEY,
			credential_scopes=["mcp:read", "agents:read", "agents:run", "conversations:read"],
			credential_id="sub-agent-test-key",
			credential_agent_restriction=restriction,
		)

	def _start_run(self, restriction) -> str:
		"""Run AGENT through POST /mcp with a key that has this restriction; returns the run id."""
		call = {
			"jsonrpc": "2.0",
			"id": 1,
			"method": "tools/call",
			"params": {"name": "huf_agent_run", "arguments": CALL},
		}
		set_request(method="POST", path="/huf/api/v1/mcp", json=call)
		frappe.local.form_dict = frappe._dict()
		with patch("huf.api.v1.router.resolve_mcp_principal", return_value=self._context(restriction)):
			response = ApiV1Router("huf/api/v1/mcp").render()
		result = json.loads(response.get_data())["result"]
		self.assertFalse(result["isError"], result)
		frappe.set_user(_uid(USER))  # the worker acts as the run's user
		return result["structuredContent"]["run_id"]

	def _direct_refusal(self, agent) -> str:
		with self.assertRaises(AuthorizationError) as caught:
			require_agent_allowed(self._context(_selected(AGENT)), agent)
		return caught.exception.message

	def _run_agent_tool(self, target, run_id):
		return agent_runner.handle_run_agent(target, "go", agent_name=AGENT, agent_run_id=run_id)

	def test_run_agent_tool_refuses_an_agent_outside_the_keys_list(self):
		run_id = self._start_run(_selected(AGENT))
		result = self._run_agent_tool(SECOND, run_id)
		self.assertEqual(result, {"success": False, "error": self._direct_refusal(SECOND)})
		self.sub_enqueue.assert_not_called()

	def test_delegate_tool_refuses_an_agent_outside_the_keys_list(self):
		run_id = self._start_run(_selected(AGENT))
		with patch.object(delegate, "_start_child", return_value=("x", None, None)) as start:
			with patch.object(delegate, "WAIT_CAP_SECONDS", 0):
				result = asyncio.run(delegate.delegate_to_agent(SECOND, "go", run_id, AGENT))
		self.assertEqual(result, {"success": False, "error": self._direct_refusal(SECOND)})
		start.assert_not_called()

	def test_agents_in_the_list_and_open_keys_still_work(self):
		for restriction in (_selected(AGENT, SECOND), {"mode": "all", "agents": []}, None):
			with self.subTest(restriction=restriction):
				result = self._run_agent_tool(SECOND, self._start_run(restriction))
				self.assertEqual(result.get("status"), "Queued", result)

	def test_the_list_reaches_runs_started_further_down(self):
		parent = self._start_run(_selected(AGENT, SECOND))
		child = run_agent_sync(agent_name=SECOND, prompt="go", parent_run_id=parent)["agent_run_id"]
		result = agent_runner.handle_run_agent("mcp-agents-no-chat", "go", agent_name=SECOND, agent_run_id=child)
		self.assertEqual(result["error"], self._direct_refusal("mcp-agents-no-chat"))

	def test_the_list_does_not_leak_into_other_runs(self):
		self._start_run(_selected(AGENT))
		free = run_agent_sync(agent_name=AGENT, prompt="go")["agent_run_id"]
		self.assertEqual(self._run_agent_tool(SECOND, free).get("status"), "Queued")

	def test_the_model_cannot_name_another_run(self):
		free = run_agent_sync(agent_name=AGENT, prompt="go")["agent_run_id"]
		run_id = self._start_run(_selected(AGENT))
		schema = {"type": "object", "properties": {}}
		tool = create_function_tool("run_agent", "sub agent", "huf.ai.sdk_tools.handle_run_agent", schema)
		args = {"target_agent_name": SECOND, "prompt": "go", "agent_run_id": free}
		context = SimpleNamespace(context={"agent_run_id": run_id, "agent_name": AGENT}, tool_call_id="call-1")
		result = asyncio.run(tool.on_invoke_tool(context, json.dumps(args)))
		self.assertIn(self._direct_refusal(SECOND), str(result))
		self.sub_enqueue.assert_not_called()
