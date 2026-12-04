# Copyright (c) 2026, Tridz Technologies Pvt Ltd and Contributors
# See license.txt

"""
Hub flow builder, third iteration: next_step after a saved draft, draft-copy messaging, the webhook secret
sentence, the 'trigger' alias and plain format errors.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_iteration3
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.graph.error_copy import describe_error
from huf.ai.graph.validator import ValidationError
from huf.ai.tools import _registry
from huf.ai.tools.hub import flow_builder
from huf.ai.tools.hub import flow_guidance as guidance

CRON = "0 9 * * *"


def _admin():
	return patch.object(frappe, "get_roles", return_value=["System Manager"])


class TestIteration3(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._made:
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _create(self, name, trigger=None, ops=None):
		with _admin():
			res = flow_builder.create_flow_draft(
				name=name, trigger=trigger or {"kind": "schedule", "config": {"cron": CRON}}, ops=ops, confirm=True
			)
		self.assertTrue(res["ok"], res)
		self._made.append(res["flow_id"])
		return res

	def test_saved_create_tells_the_model_to_preview_publish(self):
		res = self._create("Iter3 next step")
		self.assertIn("preview_flow_publish", res["next_step"])
		self.assertEqual(res["status"], "Draft")

	def test_saved_update_carries_next_step_and_preview_does_not(self):
		fid = self._create("Iter3 update")["flow_id"]
		ops = [{"op": "move", "node_id": "trigger_schedule_1", "x": 5, "y": 6}]
		with _admin():
			preview = flow_builder.update_flow_draft(flow_id=fid, ops=ops)
			saved = flow_builder.update_flow_draft(flow_id=fid, ops=ops, confirm=True)
		self.assertNotIn("next_step", preview)
		self.assertIn("preview_flow_publish", saved["next_step"])

	def test_fork_of_active_flow_says_it_is_a_copy_and_original_keeps_running(self):
		fid = self._create("Iter3 daily")["flow_id"]
		frappe.db.set_value("Flow Definition", fid, "status", "Active")
		with _admin():
			fork = flow_builder.fork_flow_to_draft(flow_id=fid)
		self._made.append(fork["flow_id"])
		self.assertTrue(fork["is_draft_copy"])
		self.assertEqual(fork["original_flow_id"], fid)
		self.assertTrue(fork["original_still_active"])
		self.assertIn("still Active", fork["user_message"])
		self.assertIn("does not replace", fork["user_message"])
		self.assertIn("preview_flow_publish", fork["next_step"])

	def test_updating_the_copy_repeats_the_copy_message(self):
		fid = self._create("Iter3 daily copy")["flow_id"]
		frappe.db.set_value("Flow Definition", fid, "status", "Active")
		with _admin():
			fork = flow_builder.fork_flow_to_draft(flow_id=fid)
			self._made.append(fork["flow_id"])
			res = flow_builder.update_flow_draft(
				flow_id=fork["flow_id"], ops=[{"op": "update_node_config", "node_id": "trigger_schedule_1", "config": {"cron": "0 7 * * *"}}], confirm=True
			)
		self.assertTrue(res["is_draft_copy"], res)
		self.assertEqual(res["original_flow_id"], fid)
		self.assertTrue(res["original_still_active"])
		self.assertIn("unpublished draft copy", res["user_message"])

	def test_publish_preview_of_a_copy_says_the_original_is_not_replaced(self):
		fid = self._create("Iter3 preview copy")["flow_id"]
		frappe.db.set_value("Flow Definition", fid, "status", "Active")
		with _admin():
			fork = flow_builder.fork_flow_to_draft(flow_id=fid)
			self._made.append(fork["flow_id"])
			prev = flow_builder.preview_flow_publish(flow_id=fork["flow_id"])
		self.assertTrue(prev["is_draft_copy"])
		self.assertIn("does not replace", prev["user_message"])
		self.assertIn("publish_flow_draft", prev["next_step"])

	def test_webhook_without_secret_gets_the_canvas_sentence(self):
		res = self._create("Iter3 hook", trigger={"kind": "webhook", "config": {}})
		self.assertIn("secret must be set on the trigger step in the canvas before the flow can be published", res["user_message"])

	def test_connect_from_trigger_alias_reaches_the_real_trigger(self):
		fid = self._create("Iter3 alias")["flow_id"]
		ops = [
			{"op": "add_node", "type": "output", "id": "done", "config": {}},
			{"op": "connect", "from": "trigger", "to": "done"},
		]
		with _admin():
			res = flow_builder.update_flow_draft(flow_id=fid, ops=ops, confirm=True)
		self.assertTrue(res["ok"], res)
		graph = json.loads(frappe.db.get_value("Flow Definition", fid, "definition_json"))
		trigger = next(n for n in graph["nodes"] if n["type"] == "trigger.schedule")
		self.assertEqual(trigger["next"], "done")

	def test_unknown_step_lists_the_real_ids(self):
		fid = self._create("Iter3 unknown")["flow_id"]
		with _admin():
			res = flow_builder.update_flow_draft(fid, [{"op": "connect", "from": "nope", "to": "schedule_1"}])
		self.assertFalse(res["ok"])
		self.assertIn("schedule_1", res["error"]["message"])
		self.assertIn("Did you mean", res["error"]["message"])

	def test_tool_descriptions_require_the_preview_after_saving(self):
		by_name = {t["tool_name"]: t["description"] for t in _registry.FLOW_BUILDER_WRITE_TOOLS}
		for name in ("create_flow_draft", "update_flow_draft"):
			self.assertIn("preview_flow_publish", by_name[name])
		self.assertIn("does not replace", by_name["fork_flow_to_draft"])

	def test_outcome_format_error_names_the_shape(self):
		graph = {"nodes": [{"id": "end", "type": "output", "config": {}}]}
		err = ValidationError("SCHEMA", "end", "config.outcome", "'Refund sent' is not of type 'object'")
		text = describe_error(graph, err)
		self.assertIn('{"label": "Refund sent", "tone": "good"}', text)
		self.assertIn("good, neutral, bad", text)

	def test_generic_format_error_names_the_expected_type(self):
		err = ValidationError("SCHEMA", "n1", "config.limit", "'x' is not of type 'integer'")
		self.assertIn("Expected: a whole number.", describe_error({"nodes": [{"id": "n1", "type": "tool.call"}]}, err))

	def test_guidance_webhook_helper(self):
		self.assertTrue(guidance.webhook_secret_missing({"nodes": [{"type": "trigger.webhook", "config": {}}]}))
		self.assertFalse(guidance.webhook_secret_missing({"nodes": [{"type": "trigger.webhook", "config": {"secret": "s"}}]}))
		self.assertFalse(guidance.webhook_secret_missing({"nodes": [{"type": "trigger.schedule", "config": {}}]}))
