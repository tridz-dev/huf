# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""
Integration tests for T06-PR8: trace and diagnosis tools for the Hub.

Covers the builder gate and permission denial on every new handler, the tool-call trace shape (no arguments or
results), the registry and read-effect wiring, and a real failed run diagnosed end to end.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_diagnosis
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.app_seeding.hub_orchestrator import BUILDER_TOOL_NAMES
from huf.ai.flow.testrun.effects import tool_effect
from huf.ai.tools import _registry
from huf.ai.tools.hub import flow_builder

NEW_TOOLS = ("get_flow_run_trace", "diagnose_flow_run", "get_agent_run_trace")


class TestDiagnosisWiring(IntegrationTestCase):
	def test_tools_are_registered_and_attached_to_builder(self):
		names = {row["tool_name"] for row in _registry.FLOW_BUILDER_DIAGNOSIS_TOOLS}
		self.assertEqual(names, set(NEW_TOOLS))
		for name in NEW_TOOLS:
			self.assertIn(name, BUILDER_TOOL_NAMES)
			self.assertEqual(tool_effect(name), "reads")

	def test_plain_user_is_refused_by_every_new_handler(self):
		with patch.object(frappe, "get_roles", return_value=["Huf User"]):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.get_flow_run_trace(flow_run_id="x")
			with self.assertRaises(frappe.PermissionError):
				flow_builder.diagnose_flow_run(flow_run_id="x")
			with self.assertRaises(frappe.PermissionError):
				flow_builder.get_agent_run_trace(run_id="x")

	def test_kill_switch_refuses_diagnosis(self):
		with patch.dict(frappe.conf, {flow_builder.KILL_SWITCH_KEY: 0}):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.diagnose_flow_run(flow_run_id="x")

	def test_unknown_run_is_not_found(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			with self.assertRaises(frappe.DoesNotExistError):
				flow_builder.get_flow_run_trace(flow_run_id="FR-does-not-exist")
			with self.assertRaises(frappe.DoesNotExistError):
				flow_builder.diagnose_flow_run(flow_run_id="FR-does-not-exist")


class TestFailedRunDiagnosis(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		graph = {
			"schema_version": 1,
			"entry": "trigger",
			"nodes": [
				{"id": "trigger", "type": "trigger.manual", "config": {}, "next": "send"},
				{"id": "send", "type": "tool.call", "config": {"tool_id": "x", "input": "Hi {customer}"}},
			],
		}
		self.flow = frappe.get_doc(
			{
				"doctype": "Flow Definition",
				"flow_id": f"_t06-pr8-{frappe.generate_hash(length=8)}",
				"flow_name": "Diagnosis Flow",
				"status": "Draft",
				"definition_json": json.dumps(graph),
			}
		)
		self.flow.flags.ignore_validate = True
		self.flow.insert(ignore_permissions=True)
		self.run = frappe.get_doc(
			{
				"doctype": "Agent Flow Run",
				"flow_definition": self.flow.name,
				"flow_id": self.flow.flow_id,
				"status": "Failed",
				"trigger_type": "Manual",
				"run_mode": "Test",
				"current_node_id": "send",
				"last_error": "Unknown variable 'customer'.",
			}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.db.delete("Agent Tool Call", {"flow_run": self.run.name})
		frappe.delete_doc("Agent Flow Run", self.run.name, ignore_permissions=True, force=True)
		frappe.delete_doc("Flow Definition", self.flow.name, ignore_permissions=True, force=True)

	def test_diagnosis_names_step_and_offers_validated_clear_op(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			result = flow_builder.diagnose_flow_run(flow_run_id=self.run.name)
		self.assertEqual(result["cause_code"], "MISSING_VARIABLE")
		self.assertEqual(result["failed_node"], "send")
		self.assertEqual(
			result["suggested_patch"]["ops"],
			[{"op": "update_node_config", "node_id": "send", "config": {"input": None}}],
		)

	def test_trace_lists_tool_calls_without_arguments_or_results(self):
		frappe.get_doc(
			{
				"doctype": "Agent Tool Call",
				"flow_run": self.run.name,
				"flow_node_id": "send",
				"tool": "frappe_create_record",
				"status": "Failed",
				"error_message": "You do not have permission to create Invoice for a@example.com",
				"tool_args": {"secret": "do-not-leak"},
				"tool_result": {"raw": "do-not-leak"},
			}
		).insert(ignore_permissions=True)
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			trace = flow_builder.get_flow_run_trace(flow_run_id=self.run.name)
		self.assertEqual(trace["run"]["status"], "Failed")
		self.assertEqual(len(trace["steps"]), 1)
		self.assertNotIn("do-not-leak", json.dumps(trace))
		self.assertNotIn("a@example.com", json.dumps(trace))

	def test_diagnosis_of_run_with_failed_tool_call_is_high_confidence(self):
		frappe.get_doc(
			{
				"doctype": "Agent Tool Call",
				"flow_run": self.run.name,
				"flow_node_id": "send",
				"tool": "frappe_create_record",
				"status": "Failed",
				"error_message": "You do not have permission to create Invoice.",
			}
		).insert(ignore_permissions=True)
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			result = flow_builder.diagnose_flow_run(flow_run_id=self.run.name)
		self.assertEqual(result["cause_code"], "TOOL_PERMISSION_DENIED")
		self.assertEqual(result["confidence"], "high")
		self.assertEqual(result["suggested_patch"], {"ops": []})
