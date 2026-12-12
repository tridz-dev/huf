"""Eval-mode isolation: classification, default-deny, gates and scope cleanup.
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_sandbox
"""

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.evals import sandbox
from huf.ai.memory.extraction import should_extract_memory
from huf.ai.tools import invocation
from huf.ai.tools._registry import ALL_INTEGRATION_TOOLS, side_effect_classified


class TestClassification(IntegrationTestCase):
	def test_every_registered_tool_is_classified(self):
		missing = [t["tool_name"] for t in ALL_INTEGRATION_TOOLS if not side_effect_classified(t["tool_name"])]
		self.assertEqual(missing, [], "classify these tools in _registry.py / flow/testrun/effects.py")

	def test_every_tool_has_valid_side_effect(self):
		for tool in ALL_INTEGRATION_TOOLS:
			self.assertIn(tool.get("side_effect"), sandbox.SIDE_EFFECTS, tool["tool_name"])

	def test_unknown_tool_defaults_to_write(self):
		self.assertEqual(sandbox.side_effect_for("brand_new_tool_xyz"), sandbox.WRITE)

	def test_known_classes(self):
		self.assertEqual(sandbox.side_effect_for("gmail_send_email"), sandbox.EXTERNAL)
		self.assertEqual(sandbox.side_effect_for("frappe_get_record"), sandbox.READ)
		self.assertEqual(sandbox.side_effect_for("render_chart"), sandbox.NONE)
		self.assertEqual(sandbox.side_effect_for("frappe_create_record"), sandbox.WRITE)

	def test_http_get_not_more_permissive_than_registry(self):
		self.assertEqual(sandbox.side_effect_for("http_request", {"method": "POST"}), sandbox.WRITE)

	def test_mcp_external_unless_allowlisted(self):
		self.assertEqual(sandbox.side_effect_for("mcp__s__t", None, "MCP"), sandbox.EXTERNAL)
		with sandbox.eval_mode(read_only_mcp=["mcp__s__t"]):
			self.assertEqual(sandbox.side_effect_for("mcp__s__t", None, "MCP"), sandbox.READ)


class TestScope(IntegrationTestCase):
	def test_inactive_by_default_and_gate_is_noop(self):
		self.assertFalse(sandbox.is_eval_active())
		self.assertIsNone(sandbox.gate_tool_call("gmail_send_email", {}, {}))

	def test_cleared_in_finally_even_on_error(self):
		with self.assertRaises(RuntimeError):
			with sandbox.eval_mode("EVR-1"):
				self.assertTrue(sandbox.is_eval_active())
				self.assertTrue(frappe.local.flags.huf_eval)
				raise RuntimeError("boom")
		self.assertFalse(sandbox.is_eval_active())
		self.assertFalse(frappe.local.flags.huf_eval)

	def test_nested_scopes_restore_outer(self):
		with sandbox.eval_mode("outer") as outer:
			with sandbox.eval_mode("inner"):
				self.assertEqual(sandbox.current().evaluation_run, "inner")
			self.assertIs(sandbox.current(), outer)

	def test_payload_roundtrip_to_child(self):
		with sandbox.eval_mode("EVR-2", allow_live_tools=["x"], tool_mocks={"a": {"ok": 1}}):
			payload = sandbox.context_payload()
		self.assertIsNone(sandbox.context_payload())
		with sandbox.eval_mode_from_payload(payload) as ctx:
			self.assertEqual(ctx.evaluation_run, "EVR-2")
			self.assertEqual(ctx.allow_live_tools, frozenset({"x"}))
		self.assertFalse(sandbox.is_eval_active())
		with sandbox.eval_mode_from_payload(None) as ctx:
			self.assertIsNone(ctx)

	def test_gate_blocks_write_and_records(self):
		with sandbox.eval_mode("EVR-3") as ctx:
			out = json.loads(sandbox.gate_tool_call("gmail_send_email", {"to": "a@b.c"}))
			self.assertTrue(out["simulated"])
			self.assertEqual(ctx.intercepted[0]["tool"], "gmail_send_email")
			self.assertEqual(ctx.intercepted[0]["side_effect"], "external")

	def test_gate_runs_reads(self):
		with sandbox.eval_mode("EVR-4") as ctx:
			self.assertIsNone(sandbox.gate_tool_call("frappe_get_record", {}))
			self.assertEqual(ctx.intercepted, [])

	def test_mock_and_allow_list(self):
		with sandbox.eval_mode("EVR-5", allow_live_tools=["frappe_create_record"], tool_mocks={"gmail_send_email": {"id": "m1"}}):
			self.assertEqual(json.loads(sandbox.gate_tool_call("gmail_send_email", {})), {"id": "m1"})
			self.assertIsNone(sandbox.gate_tool_call("frappe_create_record", {}))

	def test_missing_flag_in_child_fails_closed_via_run_kind(self):
		with patch("frappe.db.get_value", return_value="eval"):
			self.assertIsNotNone(sandbox.gate_tool_call("gmail_send_email", {}, {"agent_run_id": "RUN-X"}))
		with patch("frappe.db.get_value", side_effect=RuntimeError("db down")):
			self.assertIsNotNone(sandbox.gate_tool_call("gmail_send_email", {}, {"agent_run_id": "RUN-X"}))
		with patch("frappe.db.get_value", return_value="agent"):
			self.assertIsNone(sandbox.gate_tool_call("gmail_send_email", {}, {"agent_run_id": "RUN-X"}))

	def test_child_runs_inherit_eval_run_kind(self):
		self.assertEqual(sandbox.run_kind_for_new_run(None), None)
		with sandbox.eval_mode():
			self.assertEqual(sandbox.run_kind_for_new_run(None), "eval")
			self.assertEqual(sandbox.run_kind_for_new_run("orchestrator"), "eval")
			self.assertEqual(sandbox.run_kind_for_new_run("memory_extraction"), "memory_extraction")

	def test_live_send_forced_off(self):
		from huf.ai.flow.testrun import gate

		with patch("frappe.db.get_value", return_value=1):
			self.assertTrue(gate.live_send_on("F"))
			with sandbox.eval_mode():
				self.assertFalse(gate.live_send_on("F"))

	def test_agent_tool_gate_and_mcp_path(self):
		from huf.ai.flow.testrun.gate import agent_tool_gate

		with sandbox.eval_mode():
			self.assertIsNotNone(agent_tool_gate("frappe_create_record", {}, {}))

	def test_memory_extraction_skipped_for_eval(self):
		self.assertFalse(should_extract_memory({"enable_memory": 1, "memory_policy": "x"}, "eval"))
		self.assertTrue(should_extract_memory({"enable_memory": 1, "memory_policy": "x"}, "agent"))


class TestInvokeToolPath(IntegrationTestCase):
	def _run(self):
		handler = MagicMock(return_value={"wrote": True})
		doc = {"name": None, "tool_name": "custom_write", "types": "Create Document", "function_path": None,
			"allowed_for_guest": False, "blocking": False}
		patches = (
			patch.object(invocation, "resolve_tool_doc", return_value=doc),
			patch.object(invocation, "resolve_function_path", return_value="x.y"),
			patch.object(invocation, "get_function_from_name", return_value=handler),
			patch.object(invocation, "check_tool_permission", return_value={"allowed": True}),
		)
		return handler, patches

	def test_write_tool_not_executed_in_eval(self):
		handler, (p1, p2, p3, p4) = self._run()
		with p1, p2, p3, p4, sandbox.eval_mode() as ctx:
			res = invocation.invoke_tool_sync("custom_write", {})
		handler.assert_not_called()
		self.assertTrue(res.success)
		self.assertEqual(ctx.intercepted[0]["tool"], "custom_write")

	def test_write_tool_executed_outside_eval(self):
		handler, (p1, p2, p3, p4) = self._run()
		with p1, p2, p3, p4:
			invocation.invoke_tool_sync("custom_write", {})
		handler.assert_called_once()
