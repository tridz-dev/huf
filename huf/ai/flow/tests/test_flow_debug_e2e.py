"""Test-run debugger end to end through the real engine (T05-PR10): snapshot, breakpoint stop, continue, rewind."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow import api as flow_api
from huf.ai.flow.debug import breakpoints, inspector
from huf.ai.flow.debug import api as debug_api
from huf.ai.flow.engine import create_flow_run
from huf.ai.flow.engine import run_flow as engine_run_flow
from huf.testing.factories import make_agent_tool_function

_LIMITS = {
	"max_nodes": 20, "max_rows": 1000, "max_output_bytes": 100_000, "max_parallel_calls": 1,
	"max_foreach_iterations": 1, "max_external_calls": 5, "max_writes": 0, "max_wall_time_ms": 5000, "fail_closed": True,
}
_OK = {"success": True, "result": {"ok": 1}}


class TestFlowDebugE2E(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		tool = make_agent_tool_function(
			tool_name=f"_test_dbg_{frappe.generate_hash(length=8)}",
			types="App Provided",
			description="Test tool",
			function_path="huf.ai.tools.telegram.handle_action",
			params='{"type": "object", "properties": {"action": {"type": "string"}}, "required": ["action"]}',
			is_read_only=1,
		)
		self.tool = tool
		call = lambda i, nxt=None: {  # noqa: E731
			"id": i, "type": "tool.call", "config": {"tool_id": tool.tool_name, "input": {"action": "x"}}, **({"next": nxt} if nxt else {})
		}
		definition = {
			"schema_version": "1.0.0", "profile": "flow", "fingerprint": "0" * 64, "entry": "start",
			"nodes": [
				{"id": "start", "type": "trigger.webhook", "config": {"method": "POST", "secret": "test-webhook-secret-0123456789abcdef"}, "next": "a"},
				call("a", "b"),
				call("b"),
			],
			"contract": {
				"input_schema": {"type": "object"}, "output_schema": {"type": "object"}, "applies_when": [],
				"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"}, "limits": _LIMITS,
			},
		}
		self.flow_id = f"_test-dbg-e2e-{frappe.generate_hash(length=8)}"
		flow_api.save_flow_definition(self.flow_id, definition)
		self.runs = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self.runs:
			inspector.clear(name)
			frappe.delete_doc("Agent Flow Run", name, ignore_permissions=True, force=True)
		breakpoints.set_one(self.flow_id, "b", False, user="Administrator")
		frappe.delete_doc("Flow Definition", self.flow_id, ignore_permissions=True, force=True)
		frappe.delete_doc("Agent Tool Function", self.tool.name, ignore_permissions=True, force=True)
		frappe.db.commit()

	def _start(self, mode):
		run = create_flow_run(flow_id=self.flow_id, payload={"api_key": "sk-live"}, trigger_type="Webhook", mode=mode)
		self.runs.append(run.name)
		return run

	def test_breakpoint_stop_continue_and_rewind(self):
		breakpoints.set_one(self.flow_id, "b", True, user="Administrator")
		run = self._start("test")
		with patch("huf.ai.flow.engine.execute_tool", return_value=_OK):
			engine_run_flow(run.name)
			run.reload()
			self.assertEqual(run.status, "Waiting Timer")
			self.assertEqual(run.current_node_id, "b")
			self.assertTrue(debug_api._stopped_at_breakpoint(run.name))
			self.assertIn("b", [s["node_id"] for s in debug_api.get_debug_steps(run.name)])
			self.assertNotIn("sk-live", str(debug_api.get_debug_snapshot(run.name, "b")))

			self.assertTrue(debug_api.continue_from_breakpoint(run.name)["continued"])
			engine_run_flow(run.name)  # enqueue is not served in a test
			run.reload()
			self.assertEqual(run.status, "Success", run.last_error)

			with patch("frappe.enqueue"):
				debug_api.rewind_run(run.name, "a")
			run.reload()
			self.assertEqual((run.status, run.current_node_id), ("Running", "a"))
			engine_run_flow(run.name)
			run.reload()
			self.assertEqual(run.status, "Waiting Timer")  # replay stops at the breakpoint again
			self.assertEqual(run.current_node_id, "b")

	def test_real_run_ignores_breakpoints_and_snapshots(self):
		breakpoints.set_one(self.flow_id, "b", True, user="Administrator")
		run = self._start("real")
		with patch("huf.ai.flow.engine.execute_tool", return_value=_OK):
			engine_run_flow(run.name)
		run.reload()
		self.assertEqual(run.status, "Success", run.last_error)
		self.assertEqual(inspector.list_steps(run.name), [])
