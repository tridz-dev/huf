# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""
Tests for Hub flow-builder usability: one confirm rule, name-as-flow_id errors, enum options in discovery and in
validation errors, the gateway listing, the "no log step" guidance and the /huf/flows/<id> link.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_usability
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.builder import discovery, flow_lookup
from huf.ai.graph.error_copy import describe_error
from huf.ai.graph.validator import ValidationError
from huf.ai.tools import _registry
from huf.ai.tools.hub import flow_builder

CRON = "0 9 * * *"


def _admin():
	return patch.object(frappe, "get_roles", return_value=["System Manager"])


def _notify_ops(category="service"):
	return [
		{
			"op": "add_node",
			"type": "send.message",
			"id": "notify",
			"config": {"gateway": "gw-x", "recipient": "$member", "text": "Good morning", "category": category},
		}
	]


class TestConfirmRule(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._made:
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)

	def _saved(self, name="Usability flow"):
		with _admin():
			res = flow_builder.create_flow_draft(name=name, trigger={"kind": "schedule", "config": {"cron": CRON}}, confirm=True)
		self.assertTrue(res["ok"], res)
		self._made.append(res["flow_id"])
		return res

	def test_create_without_confirm_previews_and_returns_no_flow_id(self):
		before = frappe.db.count("Flow Definition")
		with _admin():
			res = flow_builder.create_flow_draft(name="Usability preview", trigger={"kind": "schedule", "config": {"cron": CRON}})
		self.assertTrue(res["ok"])
		self.assertFalse(res["saved"])
		self.assertIsNone(res["flow_id"])
		self.assertIn("nothing was saved", res["message"])
		self.assertIn("confirm=true", res["message"])
		self.assertEqual(frappe.db.count("Flow Definition"), before)

	def test_saved_create_returns_id_and_flow_link(self):
		res = self._saved()
		self.assertTrue(res["saved"])
		self.assertEqual(res["flow_url"], f"/huf/flows/{res['flow_id']}")
		self.assertNotIn("/agents/", res["flow_url"])

	def test_update_without_confirm_previews_and_does_not_save(self):
		res = self._saved("Usability update preview")
		before = frappe.db.get_value("Flow Definition", res["flow_id"], "definition_json")
		with _admin():
			out = flow_builder.update_flow_draft(flow_id=res["flow_id"], ops=_notify_ops())
		self.assertTrue(out["ok"], out)
		self.assertFalse(out["saved"])
		self.assertIn("nothing was saved", out["message"])
		self.assertEqual(out["flow_url"], f"/huf/flows/{res['flow_id']}")
		self.assertEqual(frappe.db.get_value("Flow Definition", res["flow_id"], "definition_json"), before)

	def test_flow_name_as_flow_id_names_the_real_id(self):
		res = self._saved("Usability named flow")
		with _admin(), self.assertRaises(frappe.DoesNotExistError) as ctx:
			flow_builder.update_flow_draft(flow_id="Usability named flow", ops=_notify_ops(), confirm=True)
		message = str(ctx.exception)
		self.assertIn("NAME", message)
		self.assertIn(f"flow_id='{res['flow_id']}'", message)

	def test_name_hint_is_withheld_when_the_flow_is_not_readable(self):
		res = self._saved("Usability hidden flow")
		with _admin(), patch.object(discovery, "_flow_readable", return_value=False):
			with self.assertRaises(frappe.DoesNotExistError) as ctx:
				flow_builder.update_flow_draft(flow_id="Usability hidden flow", ops=_notify_ops(), confirm=True)
			with self.assertRaises(frappe.DoesNotExistError) as ctx_get:
				flow_builder.get_flow(flow_id="Usability hidden flow")
		for exc in (ctx, ctx_get):
			self.assertNotIn(res["flow_id"], str(exc.exception))
			self.assertNotIn("NAME of", str(exc.exception))

	def test_unknown_id_and_unknown_name_give_the_plain_error(self):
		with _admin(), self.assertRaises(frappe.DoesNotExistError) as ctx:
			flow_builder.get_flow(flow_id="no-such-flow-or-name")
		self.assertIn("Flow not found", str(ctx.exception))
		self.assertNotIn("NAME of", str(ctx.exception))

	def test_read_helpers_accept_the_name_hint_too(self):
		res = self._saved("Usability read flow")
		with _admin(), self.assertRaises(frappe.DoesNotExistError) as ctx:
			flow_builder.validate_flow_draft(flow_id="Usability read flow")
		self.assertIn(res["flow_id"], str(ctx.exception))

	def test_list_and_get_carry_the_flow_link(self):
		res = self._saved("Usability link flow")
		with _admin():
			listed = flow_builder.list_flows(query="Usability link flow")
			got = flow_builder.get_flow(flow_id=res["flow_id"])
		self.assertEqual(listed["items"][0]["flow_url"], f"/huf/flows/{res['flow_id']}")
		self.assertEqual(got["flow"]["flow_url"], f"/huf/flows/{res['flow_id']}")

	def test_confirm_wording_is_identical_in_create_and_update(self):
		tools = {t["tool_name"]: t for t in _registry.FLOW_BUILDER_WRITE_TOOLS}
		params = {
			name: next(p for p in tools[name]["parameters"] if p["fieldname"] == "confirm")
			for name in ("create_flow_draft", "update_flow_draft")
		}
		texts = {p["description"] for p in params.values()}
		self.assertEqual(len(texts), 1, texts)
		self.assertIn("Nothing is saved unless confirm=true", tools["create_flow_draft"]["description"])
		self.assertIn("Nothing is saved unless confirm=true", tools["update_flow_draft"]["description"])
		self.assertNotIn("true (default)", json.dumps(tools["create_flow_draft"]))


class TestOptionsInDiscovery(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def test_send_message_lists_category_options_gateways_hint_and_example(self):
		with _admin():
			res = flow_builder.list_flow_node_types(query="send.message")
		row = next(i for i in res["items"] if i["type"] == "send.message")
		self.assertEqual(row["config_options"]["category"], ["marketing", "service"])
		self.assertIn("list_gateways", row["description"])
		self.assertEqual(row["example_config"]["category"], "service")

	def test_describe_shows_options_and_example(self):
		with _admin():
			res = flow_builder.describe_flow_node_type(type="send.message")
		category = next(f for f in res["fields"] if f["name"] == "category")
		self.assertEqual(category["options"], ["marketing", "service"])
		self.assertIn("example_config", res)
		self.assertIn("list_gateways", res["description"])

	def test_listing_says_it_is_the_only_source_and_there_is_no_log_step(self):
		with _admin():
			res = flow_builder.list_flow_node_types()
		self.assertIn("only source of valid step types", res["step_types_note"])
		self.assertIn("no 'log'", res["step_types_note"])
		types = {i["type"] for i in res["items"]}
		self.assertFalse({"log", "data.log"} & types)
		for real in ("state.set", "transform", "output"):
			self.assertIn(real, res["step_types_note"])

	def test_alternatives_named_in_the_note_exist(self):
		with _admin():
			types = {i["type"] for i in flow_builder.list_flow_node_types()["items"]}
		self.assertTrue({"state.set", "transform", "output", "send.message"} <= types)

	def test_tool_descriptions_say_no_log_step(self):
		tools = {t["tool_name"]: t for t in _registry.FLOW_BUILDER_READ_TOOLS + _registry.FLOW_BUILDER_WRITE_TOOLS}
		self.assertIn("no 'log'", tools["list_flow_node_types"]["description"])
		self.assertIn("no 'log'", tools["update_flow_draft"]["description"])


class TestEnumErrorText(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def test_enum_error_names_field_and_allowed_values(self):
		err = ValidationError("SCHEMA", "n1", "nodes[1].config.category", "'bogus' is not one of ['marketing', 'service']")
		text = describe_error({"nodes": [{"id": "n1", "type": "send.message"}]}, err)
		self.assertIn("choose a valid option (category)", text)
		self.assertIn("Allowed values: marketing, service.", text)

	def test_enum_error_without_a_readable_list_keeps_the_old_sentence(self):
		err = ValidationError("SCHEMA", "n1", "nodes[1].config.category", "'bogus' is not one of")
		self.assertTrue(describe_error(None, err).endswith("(category)."))

	def test_invalid_category_in_a_draft_lists_the_options(self):
		with _admin():
			res = flow_builder.create_flow_draft(
				name="Usability enum", trigger={"kind": "schedule", "config": {"cron": CRON}}, ops=_notify_ops("promo")
			)
		self.assertFalse(res["ok"], res)
		self.assertEqual(res["error"]["code"], "INVALID_GRAPH")
		self.assertIn("category", res["error"]["message"])
		self.assertIn("marketing, service", res["error"]["message"])


class TestListGateways(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def _rows(self):
		return [
			frappe._dict(name="wa-main", provider="WhatsApp", is_enabled=1, connection_state="Connected"),
			frappe._dict(name="tg-off", provider="Telegram", is_enabled=0, connection_state=None),
			frappe._dict(name="secret-gw", provider="Slack", is_enabled=1, connection_state=None),
		]

	def _permission(self, doctype, ptype="read", doc=None, **_kw):
		return doc != "secret-gw"

	def test_lists_name_type_and_status_for_readable_gateways_only(self):
		with _admin(), patch.object(frappe, "get_list", return_value=self._rows()), patch.object(
			frappe, "has_permission", side_effect=self._permission
		):
			res = flow_builder.list_gateways()
		self.assertEqual(
			res["items"],
			[
				{"gateway": "wa-main", "type": "WhatsApp", "status": "Enabled", "connection_state": "Connected"},
				{"gateway": "tg-off", "type": "Telegram", "status": "Disabled", "connection_state": None},
			],
		)

	def test_query_filters_and_empty_result_gives_a_hint(self):
		with _admin(), patch.object(frappe, "get_list", return_value=self._rows()), patch.object(
			frappe, "has_permission", side_effect=self._permission
		):
			self.assertEqual([i["gateway"] for i in flow_builder.list_gateways(query="telegram")["items"]], ["tg-off"])
			self.assertEqual(flow_builder.list_gateways(query="slack")["items"], [])
			self.assertIn("hint", flow_builder.list_gateways(query="slack"))

	def test_gate_refuses_plain_users(self):
		with patch.object(frappe, "get_roles", return_value=["Huf User"]), self.assertRaises(frappe.PermissionError):
			flow_builder.list_gateways()

	def test_registered_attached_and_read_only(self):
		from huf.ai.app_seeding.hub_orchestrator import BUILDER_TOOL_NAMES
		from huf.ai.flow.testrun.effects import tool_effect

		self.assertIn("list_gateways", {t["tool_name"] for t in _registry.FLOW_BUILDER_READ_TOOLS})
		self.assertIn("list_gateways", BUILDER_TOOL_NAMES)
		self.assertEqual(tool_effect("list_gateways"), "reads")


class TestFlowLink(IntegrationTestCase):
	def test_flow_url_is_the_flows_route_and_is_encoded(self):
		self.assertEqual(flow_lookup.flow_url("flow_abc123"), "/huf/flows/flow_abc123")
		self.assertEqual(flow_lookup.flow_url("a b/c"), "/huf/flows/a%20b%2Fc")

	def test_render_envelope_carries_the_link(self):
		out = flow_builder._with_render({"ok": True}, "flow_validation", "flow_x")
		self.assertEqual(out["render"]["data"]["flow_url"], "/huf/flows/flow_x")
