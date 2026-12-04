# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""
Tests for trigger discovery and trigger creation in the Hub flow builder.

Covers: the free-text query on list_flow_node_types, trigger rows (marked, with config schema and ports),
the category error, create_flow_draft with a schedule trigger wired to the first step, validation of the result,
the unknown-trigger error text, and that permission gates are unchanged.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_triggers
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.tools.hub import flow_builder

CRON = "0 9 * * 1-5"
TRIGGER_TYPES = {
	"trigger.schedule",
	"trigger.webhook",
	"trigger.doc-event",
	"trigger.app",
	"trigger.gateway",
	"trigger.whatsapp",
	"trigger.telegram",
}


def _stored(flow_id):
	return json.loads(frappe.db.get_value("Flow Definition", flow_id, "definition_json"))


def _admin():
	return patch.object(frappe, "get_roles", return_value=["System Manager"])


class TestTriggerDiscovery(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def test_triggers_are_listed_and_marked(self):
		with _admin():
			result = flow_builder.list_flow_node_types(category="trigger")
		by_type = {i["type"]: i for i in result["items"]}
		self.assertTrue(TRIGGER_TYPES <= set(by_type))
		for type_id in TRIGGER_TYPES:
			item = by_type[type_id]
			self.assertTrue(item["is_trigger"])
			self.assertEqual(item["category"], "trigger")
			self.assertEqual(item["output_ports"], ["next", "error"])
			self.assertTrue(item["config_schema"])
		schedule = by_type["trigger.schedule"]
		self.assertEqual(schedule["trigger_kind"], "schedule")
		self.assertIn("cron", schedule["required_config"])
		self.assertEqual({f["name"] for f in schedule["config_schema"]}, {"cron", "time_zone"})
		self.assertIn("cron", schedule["example_config"])

	def test_non_triggers_are_not_marked(self):
		with _admin():
			items = flow_builder.list_flow_node_types()["items"]
		self.assertFalse([i for i in items if i["type"].startswith("trigger.") != i["is_trigger"] and i["type"] != "trigger.unset"])
		self.assertFalse(next(i for i in items if i["type"] == "output")["is_trigger"])

	def test_full_listing_never_hides_triggers(self):
		with _admin():
			types = {i["type"] for i in flow_builder.list_flow_node_types()["items"]}
		self.assertTrue(TRIGGER_TYPES <= types)

	def test_query_matches_case_insensitively(self):
		with _admin():
			for query in ("schedule", "SCHEDULE", "cron", "run every morning on a schedule"):
				types = [i["type"] for i in flow_builder.list_flow_node_types(query=query)["items"]]
				self.assertIn("trigger.schedule", types, query)
			self.assertEqual(flow_builder.list_flow_node_types(query="schedule")["items"][0]["type"], "trigger.schedule")

	def test_query_matches_label_description_and_category(self):
		with _admin():
			everything = flow_builder.list_flow_node_types()["items"]
			sample = next(i for i in everything if i["type"] == "send.message")
			by_label = flow_builder.list_flow_node_types(query=sample["label"].upper())["items"]
			by_category = flow_builder.list_flow_node_types(query="trigger")["items"]
		self.assertIn("send.message", [i["type"] for i in by_label])
		self.assertTrue(TRIGGER_TYPES <= {i["type"] for i in by_category})

	def test_query_and_category_combine(self):
		with _admin():
			items = flow_builder.list_flow_node_types(category="trigger", query="webhook")["items"]
		self.assertEqual(items[0]["type"], "trigger.webhook")
		self.assertTrue(all(i["category"] == "trigger" for i in items))

	def test_query_without_match_is_empty_with_hint(self):
		with _admin():
			result = flow_builder.list_flow_node_types(query="zzzz-nothing-like-this")
		self.assertEqual(result["items"], [])
		self.assertIn("trigger", result["hint"])

	def test_unknown_category_lists_valid_categories(self):
		with _admin():
			with self.assertRaises(frappe.ValidationError) as ctx:
				flow_builder.list_flow_node_types(category="triggers-x")
		self.assertIn("trigger", str(ctx.exception))
		self.assertIn("Valid categories", str(ctx.exception))

	def test_describe_accepts_short_kind_and_explains_unknown(self):
		with _admin():
			described = flow_builder.describe_flow_node_type(type="schedule")
			self.assertEqual(described["type"], "trigger.schedule")
			self.assertTrue(described["is_trigger"])
			with self.assertRaises(frappe.ValidationError) as ctx:
				flow_builder.describe_flow_node_type(type="sunrise")
		self.assertIn("trigger.schedule", str(ctx.exception))

	def test_gate_unchanged_for_plain_user(self):
		with patch.object(frappe, "get_roles", return_value=["Huf User"]):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.list_flow_node_types(query="schedule")
			with self.assertRaises(frappe.PermissionError):
				flow_builder.create_flow_draft(name="x", trigger={"kind": "schedule"})


class TestCreateDraftWithTrigger(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._made:
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)

	def _create(self, **kwargs):
		with _admin():
			res = flow_builder.create_flow_draft(name="Trigger test flow", **{"confirm": True, **kwargs})
		if res.get("flow_id"):
			self._made.append(res["flow_id"])
		return res

	def _steps(self):
		return [
			{"op": "add_node", "type": "send.message", "id": "notify", "config": {}},
			{"op": "add_node", "type": "output", "id": "done", "config": {"value": "ok"}},
			{"op": "connect", "from": "notify", "to": "done"},
		]

	def test_schedule_trigger_wired_to_first_step(self):
		res = self._create(trigger={"kind": "schedule", "config": {"cron": CRON, "time_zone": "Asia/Kolkata"}}, ops=self._steps())
		self.assertTrue(res["ok"], res)
		graph = _stored(res["flow_id"])
		by_id = {n["id"]: n for n in graph["nodes"]}
		trigger = by_id[graph["entry"]]
		self.assertEqual(trigger["type"], "trigger.schedule")
		self.assertEqual(trigger["config"]["cron"], CRON)
		self.assertEqual(trigger["next"], "notify")
		self.assertNotIn("trigger.unset", [n["type"] for n in graph["nodes"]])

	def test_trigger_as_json_string_and_kind_only(self):
		res = self._create(trigger=json.dumps({"kind": "schedule", "config": {"cron": CRON}}), ops=self._steps())
		self.assertTrue(res["ok"], res)
		res = self._create(trigger="schedule")
		self.assertTrue(res["ok"], res)
		self.assertTrue(any("required" in str(w).lower() for w in res["warnings"]), res["warnings"])

	def test_preview_writes_nothing(self):
		before = frappe.db.count("Flow Definition")
		res = self._create(trigger={"kind": "schedule", "config": {"cron": CRON}}, ops=self._steps(), confirm=False)
		self.assertTrue(res["ok"])
		self.assertFalse(res["applied"])
		self.assertEqual(frappe.db.count("Flow Definition"), before)

	def test_validation_report_for_schedule_flow(self):
		res = self._create(trigger={"kind": "schedule", "config": {"cron": CRON}}, ops=self._steps())
		with _admin():
			report = flow_builder.validate_flow_draft(flow_id=res["flow_id"], mode="draft")
		self.assertNotIn("UNSET_TRIGGER", json.dumps(report))
		self.assertNotIn("NO_TRIGGER", json.dumps(report))

	def test_unset_trigger_left_blank_is_reported(self):
		res = self._create()
		with _admin():
			report = flow_builder.validate_flow_draft(flow_id=res["flow_id"], mode="publish")
		self.assertIn("UNSET_TRIGGER", json.dumps(report))

	def test_bad_schedule_and_unknown_kind_are_refused_without_saving(self):
		before = frappe.db.count("Flow Definition")
		bad = self._create(trigger={"kind": "schedule", "config": {"cron": "sometimes"}})
		self.assertFalse(bad["ok"])
		self.assertEqual(bad["error"]["code"], "INVALID_SCHEDULE")
		unknown = self._create(trigger={"kind": "sunrise"})
		self.assertFalse(unknown["ok"])
		self.assertEqual(unknown["error"]["code"], "UNKNOWN_TRIGGER")
		self.assertIn("trigger.schedule", unknown["error"]["message"])
		manual = self._create(trigger={"kind": "manual"})
		self.assertIn("no separate 'manual' trigger", manual["error"]["message"])
		self.assertEqual(frappe.db.count("Flow Definition"), before)

	def test_webhook_secret_cannot_be_set(self):
		res = self._create(trigger={"kind": "webhook", "config": {"method": "POST", "secret": "s" * 40}})
		self.assertFalse(res["ok"])
		self.assertEqual(res["error"]["code"], "FORBIDDEN_FIELD")

	def test_update_draft_can_change_trigger(self):
		res = self._create(trigger={"kind": "schedule", "config": {"cron": CRON}}, ops=self._steps())
		with _admin():
			upd = flow_builder.update_flow_draft(
				flow_id=res["flow_id"], ops=[{"op": "set_trigger", "kind": "doc-event", "config": {"doctype": "ToDo", "event": "after_insert"}}], confirm=True
			)
		self.assertTrue(upd["ok"], upd)
		graph = _stored(res["flow_id"])
		self.assertEqual({n["id"]: n for n in graph["nodes"]}[graph["entry"][0] if isinstance(graph["entry"], list) else graph["entry"]]["type"], "trigger.doc-event")

	def test_create_permission_gate_unchanged(self):
		with _admin(), patch.object(frappe, "has_permission", return_value=False):
			with self.assertRaises(frappe.PermissionError):
				flow_builder.create_flow_draft(name="nope", trigger={"kind": "schedule"})
