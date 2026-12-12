"""Changing the trigger of a draft copy through the Hub tools: one trigger, honest message, blocking validation.

Run with: bench --site <site> run-tests --app huf --module huf.ai.tests.test_hub_flow_builder_trigger_update
"""

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.builder import service
from huf.ai.flow.versions.diff import diff_graphs
from huf.ai.graph.validation.flow_validation import validate_flow
from huf.ai.graph.validator import MODE_PUBLISH
from huf.ai.tools.hub import flow_builder, flow_guidance

SCHEDULE = {"kind": "schedule", "config": {"cron": "0 9 * * *", "time_zone": "Asia/Kolkata"}}
END = [{"op": "add_node", "type": "output", "id": "send_morning", "config": {"value": "hi"}}]


def _stored(flow_id):
	return json.loads(frappe.db.get_value("Flow Definition", flow_id, "definition_json"))


def _triggers(graph):
	return [n for n in graph["nodes"] if n["type"].startswith("trigger.")]


class TestTriggerUpdate(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		for name in self._made:
			frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _active_copy(self, title):
		made = service.create_flow_draft(title, ops=END, trigger=SCHEDULE, confirm=True)
		self._made.append(made["flow_id"])
		frappe.db.set_value("Flow Definition", made["flow_id"], "status", "Active")
		copy = flow_builder.fork_flow_to_draft(flow_id=made["flow_id"])
		self._made.append(copy["flow_id"])
		return made["flow_id"], copy["flow_id"]

	def test_schedule_change_on_a_copy_is_in_place_and_stated(self):
		original, copy = self._active_copy("Trigger update daily")
		trigger_id = _triggers(_stored(copy))[0]["id"]
		graph_before = _stored(copy)
		res = flow_builder.update_flow_draft(flow_id=copy, ops=[{"op": "set_trigger", "kind": "schedule", "config": {"cron": "0 8 * * *"}}], confirm=True)
		self.assertTrue(res["saved"], res)
		self.assertEqual(next(iter(res)), "user_message")
		message = res["user_message"]
		self.assertTrue(message.startswith("Original still runs: daily at 09:00 Asia/Kolkata."), message)
		self.assertIn("Trigger now: daily at 08:00 Asia/Kolkata.", message)
		self.assertLess(message.index("Original still runs"), message.index("Trigger now"))
		stored = _stored(copy)
		self.assertEqual(len(_triggers(stored)), 1)
		self.assertEqual(_triggers(stored)[0]["id"], trigger_id)
		self.assertEqual(_triggers(stored)[0]["next"], "send_morning")
		self.assertEqual(_triggers(_stored(original))[0]["config"]["cron"], "0 9 * * *")
		self.assertTrue(res["publishable"], res["validation_problems"])
		diff = diff_graphs(graph_before, _stored(copy))
		self.assertEqual((diff["summary"]["added"], diff["summary"]["removed"]), (0, 0))
		self.assertEqual([c["id"] for c in diff["changed"]], [trigger_id])

	def test_trigger_argument_and_preview_message(self):
		_, copy = self._active_copy("Trigger update arg")
		prev = flow_builder.update_flow_draft(flow_id=copy, trigger={"kind": "schedule", "config": {"cron": "30 7 * * *"}})
		self.assertFalse(prev["saved"])
		self.assertIn("If saved, the trigger will be: daily at 07:30 Asia/Kolkata.", prev["user_message"])
		self.assertEqual(_triggers(_stored(copy))[0]["config"]["cron"], "0 9 * * *")  # preview wrote nothing
		res = flow_builder.update_flow_draft(flow_id=copy, trigger={"kind": "schedule", "config": {"cron": "30 7 * * *"}}, confirm=True)
		self.assertIn("Trigger now: daily at 07:30 Asia/Kolkata.", res["user_message"])

	def test_replacing_the_kind_keeps_one_connected_trigger(self):
		_, copy = self._active_copy("Trigger update kind")
		res = flow_builder.update_flow_draft(flow_id=copy, ops=[{"op": "set_trigger", "kind": "webhook", "config": {"method": "POST"}}], confirm=True)
		triggers = _triggers(_stored(copy))
		self.assertEqual([t["type"] for t in triggers], ["trigger.webhook"])
		self.assertEqual(triggers[0]["next"], "send_morning")
		self.assertIn("Trigger now: when an outside system calls its webhook.", res["user_message"])

	def test_unconnected_trigger_is_a_blocking_problem_with_a_fix(self):
		graph = _stored(self._made_graph())
		bad = json.loads(json.dumps(graph))
		bad["nodes"].append({"id": "trigger_schedule_2", "type": "trigger.schedule", "config": {"cron": "0 8 * * *"}, "next": None})
		bad["entry"] = [bad["entry"], "trigger_schedule_2"]
		result = validate_flow(bad, MODE_PUBLISH, check_people=False, check_triggers=True)
		issues = [i for i in result.issues if i.code == "TRIGGER_NOT_CONNECTED"]
		self.assertEqual([i.node_id for i in issues], ["trigger_schedule_2"])
		self.assertFalse(result.finished)
		from huf.ai.flow.builder.helpers import problems

		self.assertIn("connect", problems.fix_for("TRIGGER_NOT_CONNECTED", "trigger.schedule", "next"))
		good = json.loads(json.dumps(bad))
		good["nodes"][-1]["next"] = "send_morning"
		self.assertFalse([i for i in validate_flow(good, MODE_PUBLISH, check_people=False, check_triggers=True).issues if i.code == "TRIGGER_NOT_CONNECTED"])

	def _made_graph(self):
		made = service.create_flow_draft("Trigger unconnected src", ops=END, trigger=SCHEDULE, confirm=True)
		self._made.append(made["flow_id"])
		return made["flow_id"]

	def test_trigger_line_only_for_trigger_changes(self):
		graph = {"nodes": [{"id": "t", "type": "trigger.schedule", "config": {"cron": "0 8 * * *"}}, {"id": "a", "type": "output"}]}
		self.assertTrue(flow_guidance.trigger_changed(graph, [{"op": "set_trigger"}]))
		self.assertTrue(flow_guidance.trigger_changed(graph, [{"op": "update_node_config", "node_id": "t"}]))
		self.assertFalse(flow_guidance.trigger_changed(graph, [{"op": "update_node_config", "node_id": "a"}]))
		self.assertEqual(flow_guidance.trigger_line(graph), "Trigger now: daily at 08:00.")
