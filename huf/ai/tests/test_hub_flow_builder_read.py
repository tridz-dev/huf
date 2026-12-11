# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""
Tests for T06-PR1: read-only flow discovery tools for the Hub Orchestrator.

Covers the builder-role and kill-switch gate on every handler, permission
denial for plain users, redaction of webhook secrets and samples, bounded
output (limits, truncation), effect classification, and the hub attachment.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_read
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.app_seeding.hub_orchestrator import BUILDER_TOOL_NAMES
from huf.ai.flow.builder import discovery
from huf.ai.flow.testrun.effects import tool_effect
from huf.ai.tools import _registry
from huf.ai.tools.hub import flow_builder

READ_TOOL_NAMES = (
	"list_flows",
	"get_flow",
	"list_flow_node_types",
	"describe_flow_node_type",
	"list_flow_step_tools",
	"describe_doctype_for_flow",
	"get_flow_data_catalog",
	"validate_flow_draft",
	"list_gateways",
)
SECRET = "whsec-" + "d" * 40


def _graph_with_secret():
	return {
		"schema_version": 1,
		"entry": "trigger",
		"nodes": [
			{
				"id": "trigger",
				"type": "trigger.webhook",
				"config": {"secret": SECRET},
				"_sample": {"body": {"customer": "Priya"}},
				"next": "done",
			},
			{"id": "done", "type": "output", "config": {}},
		],
	}


class TestFlowBuilderGate(IntegrationTestCase):
	def test_plain_user_is_refused_by_every_read_handler(self):
		with patch.object(frappe, "get_roles", return_value=["Huf User"]):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.list_flows()
			with self.assertRaises(frappe.PermissionError):
				flow_builder.get_flow(flow_id="anything")
			with self.assertRaises(frappe.PermissionError):
				flow_builder.list_flow_node_types()
			with self.assertRaises(frappe.PermissionError):
				flow_builder.describe_flow_node_type(type="output")
			with self.assertRaises(frappe.PermissionError):
				flow_builder.list_flow_step_tools()
			with self.assertRaises(frappe.PermissionError):
				flow_builder.describe_doctype_for_flow(doctype="User")
			with self.assertRaises(frappe.PermissionError):
				flow_builder.get_flow_data_catalog(flow_id="x", node_id="y")

	def test_kill_switch_refuses_builder_even_when_off(self):
		with (
			patch.object(frappe, "get_roles", return_value=["System Manager"]),
			patch.object(frappe, "conf", {"huf_hub_flow_builder_enabled": 0}),
		):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.list_flows()

	def test_kill_switch_defaults_to_on(self):
		with patch.object(frappe, "conf", {}):
			self.assertTrue(flow_builder.flow_builder_enabled())
		with patch.object(frappe, "conf", {"huf_hub_flow_builder_enabled": "false"}):
			self.assertFalse(flow_builder.flow_builder_enabled())


class TestDiscoveryHelpers(IntegrationTestCase):
	def test_clamp_limit_bounds_and_defaults(self):
		self.assertEqual(discovery.clamp_limit(None), discovery.MAX_ROWS)
		self.assertEqual(discovery.clamp_limit("abc"), discovery.MAX_ROWS)
		self.assertEqual(discovery.clamp_limit(0), 1)
		self.assertEqual(discovery.clamp_limit(-5), 1)
		self.assertEqual(discovery.clamp_limit(10_000), discovery.MAX_ROWS)
		self.assertEqual(discovery.clamp_limit("7"), 7)

	def test_truncate_text_caps_length(self):
		long = "x" * (discovery.MAX_TEXT + 500)
		out = discovery.truncate_text(long)
		self.assertEqual(len(out), discovery.MAX_TEXT)
		self.assertEqual(discovery.truncate_text(None), "")
		self.assertEqual(discovery.truncate_text("short"), "short")

	def test_edges_follow_next_and_on_error(self):
		nodes = [
			{"id": "a", "next": "b"},
			{"id": "b", "next": [{"node": "c"}, "d"], "on_error": "e"},
			{"id": "c", "next": None},
		]
		edges = discovery._edges(nodes)
		self.assertIn({"from": "a", "to": "b"}, edges)
		self.assertIn({"from": "b", "to": "c"}, edges)
		self.assertIn({"from": "b", "to": "d"}, edges)
		self.assertIn({"from": "b", "to": "e", "port": "error"}, edges)
		self.assertEqual(len(edges), 4)

	def test_matches_is_case_insensitive_and_empty_query_matches_all(self):
		self.assertTrue(discovery._matches(None, "x"))
		self.assertTrue(discovery._matches("APPROV", "approval flow"))
		self.assertFalse(discovery._matches("refund", "approval flow", None))


class TestDiscoveryIntegration(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.flow_id = "T06-PR1-discovery-test"
		if frappe.db.exists("Flow Definition", self.flow_id):
			frappe.delete_doc("Flow Definition", self.flow_id, force=True, ignore_permissions=True)
		self.doc = frappe.get_doc(
			{
				"doctype": "Flow Definition",
				"flow_id": self.flow_id,
				"flow_name": "Discovery test flow",
				"status": "Draft",
				"definition_json": json.dumps(_graph_with_secret()),
			}
		)
		# Fixture graphs are partial (no profile/fingerprint); the validator is not under test here.
		self.doc.flags.ignore_validate = True
		self.doc.insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		if frappe.db.exists("Flow Definition", self.flow_id):
			frappe.delete_doc("Flow Definition", self.flow_id, force=True, ignore_permissions=True)

	def test_get_flow_never_returns_secret_or_sample(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			out = flow_builder.get_flow(flow_id=self.flow_id)
		self.assertTrue(out["ok"])
		self.assertEqual([n["id"] for n in out["nodes"]], ["trigger", "done"])
		self.assertEqual(out["entry"], "trigger")
		self.assertIn({"from": "trigger", "to": "done"}, out["edges"])
		serialized = json.dumps(out)
		self.assertNotIn(SECRET, serialized)
		self.assertNotIn("Priya", serialized)
		self.assertNotIn('"config"', serialized)

	def test_get_flow_unknown_id_raises(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			with self.assertRaises(frappe.DoesNotExistError):
				flow_builder.get_flow(flow_id="does-not-exist-t06")

	def test_list_flows_filters_by_status_and_query(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			out = flow_builder.list_flows(status="Draft", query="discovery test")
			self.assertIn(self.flow_id, [row["flow_id"] for row in out["items"]])
			active = flow_builder.list_flows(status="Active", query="discovery test")
			self.assertNotIn(self.flow_id, [row["flow_id"] for row in active["items"]])

	def test_list_flows_rejects_unknown_status(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			with self.assertRaises(frappe.ValidationError):
				flow_builder.list_flows(status="Published")

	def test_list_flows_output_is_bounded(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			out = flow_builder.list_flows(limit=1)
		self.assertLessEqual(len(out["items"]), 1)
		self.assertIn("truncated", out)

	def test_get_flow_denied_for_user_without_read_permission(self):
		with (
			patch.object(frappe, "get_roles", return_value=["Huf Manager"]),
			patch.object(frappe, "has_permission", return_value=False),
		):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.get_flow(flow_id=self.flow_id)

	def test_describe_doctype_refuses_unreadable_doctype(self):
		with (
			patch.object(frappe, "get_roles", return_value=["Huf Manager"]),
			patch.object(frappe, "has_permission", return_value=False),
		):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.describe_doctype_for_flow(doctype="User")

	def test_describe_unknown_node_type_raises(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			with self.assertRaises(frappe.ValidationError):
				flow_builder.describe_flow_node_type(type="no.such.node")

	def test_node_type_listing_is_bounded_and_deterministic(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			first = flow_builder.list_flow_node_types()
			second = flow_builder.list_flow_node_types()
		self.assertTrue(first["ok"])
		self.assertLessEqual(len(first["items"]), discovery.MAX_ROWS)
		self.assertEqual(first, second)
		types = [item["type"] for item in first["items"]]
		self.assertEqual(types, sorted(types))

	def test_known_category_filters_case_insensitively(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			everything = flow_builder.list_flow_node_types()
			category = everything["items"][0]["category"]
			filtered = flow_builder.list_flow_node_types(category=category.upper())
		self.assertTrue(filtered["items"])
		self.assertTrue(all(i["category"] == category for i in filtered["items"]))

	def test_unknown_category_is_an_error_listing_valid_ones(self):
		with patch.object(frappe, "get_roles", return_value=["System Manager"]):
			valid = {i["category"] for i in flow_builder.list_flow_node_types()["items"]}
			with self.assertRaises(frappe.ValidationError) as ctx:
				flow_builder.list_flow_node_types(category="no-such-category")
		message = str(ctx.exception)
		self.assertIn("no-such-category", message)
		for name in valid:
			self.assertIn(name, message)


class TestFlowBuilderRegistration(IntegrationTestCase):
	def test_every_read_tool_is_registered_with_a_handler(self):
		by_name = {t["tool_name"]: t for t in _registry.FLOW_BUILDER_READ_TOOLS}
		for name in READ_TOOL_NAMES:
			self.assertIn(name, by_name)
			self.assertTrue(by_name[name]["function_path"].startswith("huf.ai.tools.hub.flow_builder."))
			self.assertIn(name, {t["tool_name"] for t in _registry.ALL_INTEGRATION_TOOLS})

	def test_every_read_tool_is_attached_to_hub_orchestrator(self):
		for name in READ_TOOL_NAMES:
			self.assertIn(name, BUILDER_TOOL_NAMES)

	def test_every_read_tool_is_classified_as_reads(self):
		for name in READ_TOOL_NAMES:
			self.assertEqual(tool_effect(name), "reads", name)

	def test_existing_builder_tools_are_unchanged(self):
		for name in ("list_agents", "get_agent", "list_app_components"):
			self.assertIn(name, BUILDER_TOOL_NAMES)
			self.assertEqual(tool_effect(name), "reads")
