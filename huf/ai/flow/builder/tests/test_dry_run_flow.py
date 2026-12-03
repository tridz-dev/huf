"""Integration tests for generate_flow_test_payload and dry_run_flow (T06-PR4). Needs a bench site.

Run with: bench --site <site> run-tests --module huf.ai.flow.builder.tests.test_dry_run_flow
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.app_seeding.hub_orchestrator import BUILDER_TOOL_NAMES
from huf.ai.flow.builder import service, testing
from huf.ai.tools import _registry
from huf.ai.tools.hub import flow_builder

MARKER = "T06PR4 dry run marker"


def _make(ops, name="T06-PR4 fixture"):
	res = service.create_flow_draft(name, ops=ops, confirm=True)
	return res["flow_id"]


def _trigger_ops(cron="0 9 * * *"):
	return [
		{"op": "add_node", "type": "trigger.schedule", "id": "t1", "config": {"cron": cron}},
		{"op": "set_trigger", "node_id": "t1"},
		{"op": "remove_node", "node_id": "empty_trigger"},
	]


class TestDryRunFlow(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []
		# Earlier runs of this suite may have committed test runs; the hourly cap counts them.
		frappe.db.delete("Agent Flow Run", {"owner": "Administrator", "run_mode": "Test"})

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._made:
			frappe.db.delete("Agent Flow Run", {"flow_id": name})
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _flow(self, ops, name="T06-PR4 fixture"):
		fid = _make(ops, name)
		self._made.append(fid)
		return fid

	def _doc_create_flow(self):
		return self._flow(
			[
				*_trigger_ops(),
				{
					"op": "add_node",
					"type": "doc.create",
					"id": "mk",
					"config": {"doctype": "ToDo", "fields": {"description": MARKER}},
				},
				{"op": "connect", "from": "t1", "to": "mk"},
			]
		)

	def test_registered_and_attached(self):
		names = {t["tool_name"] for t in _registry.FLOW_BUILDER_TEST_TOOLS}
		self.assertEqual(names, {"generate_flow_test_payload", "dry_run_flow"})
		for n in names:
			self.assertIn(n, BUILDER_TOOL_NAMES)
		params = {p["fieldname"] for t in _registry.FLOW_BUILDER_TEST_TOOLS for p in t["parameters"]}
		self.assertNotIn("mode", params)

	def test_roles_and_kill_switch(self):
		fid = self._flow(_trigger_ops())
		with patch.object(frappe, "get_roles", return_value=["Huf User"]):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.generate_flow_test_payload(flow_id=fid)
			with self.assertRaises(frappe.PermissionError):
				flow_builder.dry_run_flow(flow_id=fid)
		with patch.object(frappe, "conf", {"huf_hub_flow_builder_enabled": 0}):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.dry_run_flow(flow_id=fid)

	def test_unknown_flow(self):
		with self.assertRaises(frappe.DoesNotExistError):
			flow_builder.dry_run_flow(flow_id="no-such-flow")
		with self.assertRaises(frappe.DoesNotExistError):
			flow_builder.generate_flow_test_payload(flow_id="no-such-flow")

	def test_payloads_for_doc_event_trigger(self):
		fid = self._flow(
			[
				{
					"op": "add_node",
					"type": "trigger.doc-event",
					"id": "t1",
					"config": {"doctype": "ToDo", "event": "after_insert"},
				},
				{"op": "set_trigger", "node_id": "t1"},
			]
		)
		res = flow_builder.generate_flow_test_payload(flow_id=fid, scenarios=2)
		self.assertTrue(res["ok"])
		self.assertEqual(res["trigger_type"], "trigger.doc-event")
		self.assertEqual(len(res["scenarios"]), 2)
		again = flow_builder.generate_flow_test_payload(flow_id=fid, scenarios=2)
		self.assertEqual(res["scenarios"], again["scenarios"])
		self.assertEqual(res["scenarios"][0]["payload"]["_trigger"]["doctype"], "ToDo")

	def test_payloads_hide_doctype_fields_without_read_permission(self):
		fid = self._flow(
			[
				{
					"op": "add_node",
					"type": "trigger.doc-event",
					"id": "t1",
					"config": {"doctype": "ToDo", "event": "after_insert"},
				},
				{"op": "set_trigger", "node_id": "t1"},
			]
		)
		with patch.object(frappe, "has_permission", return_value=False):
			res = testing.generate_payloads(
				frappe.get_doc("Flow Definition", fid),
				json.loads(frappe.db.get_value("Flow Definition", fid, "definition_json")),
				1,
			)
		self.assertNotIn("description", res["scenarios"][0]["payload"])

	def test_dry_run_creates_no_document_and_flags_simulated(self):
		fid = self._doc_create_flow()
		before = frappe.db.count("ToDo", {"description": MARKER})
		res = flow_builder.dry_run_flow(flow_id=fid, payload={})
		self.assertEqual(res["run_mode"], "test")
		self.assertEqual(frappe.db.count("ToDo", {"description": MARKER}), before)
		node = next(n for n in res["nodes"] if n["id"] == "mk")
		self.assertTrue(node["simulated"])
		self.assertEqual(node["effect"], "changes")
		run = frappe.db.get_value("Agent Flow Run", res["flow_run_id"], "run_mode")
		self.assertEqual(run, "Test")

	def test_unfinished_flow_is_not_run(self):
		fid = self._flow(
			[
				*_trigger_ops(),
				{"op": "add_node", "type": "doc.create", "id": "mk", "config": {}},
				{"op": "connect", "from": "t1", "to": "mk"},
			]
		)
		runs = frappe.db.count("Agent Flow Run", {"flow_id": fid})
		res = flow_builder.dry_run_flow(flow_id=fid, payload={})
		self.assertFalse(res["ok"])
		self.assertEqual(res["status"], "not_runnable")
		self.assertEqual(frappe.db.count("Agent Flow Run", {"flow_id": fid}), runs)

	def test_mode_cannot_be_real_and_live_send_untouched(self):
		fid = self._doc_create_flow()
		frappe.db.set_value("Flow Definition", fid, "live_send", 0)
		with patch(
			"huf.ai.flow.api.run_flow", wraps=__import__("huf.ai.flow.api", fromlist=["x"]).run_flow
		) as spy:
			flow_builder.dry_run_flow(flow_id=fid, payload={}, mode="real")
		self.assertEqual(spy.call_args.kwargs["mode"], "test")
		self.assertFalse(frappe.db.get_value("Flow Definition", fid, "live_send"))

	def test_payload_validation(self):
		fid = self._doc_create_flow()
		with self.assertRaises(frappe.ValidationError):
			flow_builder.dry_run_flow(flow_id=fid, payload="[1,2]")
		with self.assertRaises(frappe.ValidationError):
			flow_builder.dry_run_flow(flow_id=fid, payload="not json")
		with self.assertRaises(frappe.ValidationError):
			flow_builder.dry_run_flow(flow_id=fid, payload={"x": "y" * (testing.MAX_PAYLOAD_BYTES + 1)})

	def test_rate_limit_counts_stored_runs(self):
		fid = self._doc_create_flow()
		with patch.object(frappe, "conf", {testing.RATE_LIMIT_KEY: 1}):
			flow_builder.dry_run_flow(flow_id=fid, payload={})
			with self.assertRaises(frappe.RateLimitExceededError):
				flow_builder.dry_run_flow(flow_id=fid, payload={})

	def test_preview_redacts_and_truncates(self):
		out = testing.preview({"api_key": "sk-abcdefghijklmnopqrstuvwx", "text": "z" * 5000})
		self.assertNotIn("sk-abcdefghijklmnopqrstuvwx", out)
		self.assertLessEqual(len(out), testing.MAX_PREVIEW_CHARS)

	def test_trace_nodes_unknown_tool_treated_as_changes(self):
		graph = {
			"nodes": [
				{"id": "a", "type": "tool.call", "config": {"tool_id": "custom_unknown_tool", "input": {}}}
			]
		}
		run = {
			"context_json": {
				"__node_outputs__": {"a": {"status": "success", "simulated": True, "output": {"ok": 1}}}
			},
			"node_labels": {"a": "Custom"},
		}
		rows = testing.trace_nodes(graph, run)
		self.assertEqual(rows[0]["effect"], "changes")
		self.assertTrue(rows[0]["simulated"])
		self.assertEqual(rows[0]["label"], "Custom")
