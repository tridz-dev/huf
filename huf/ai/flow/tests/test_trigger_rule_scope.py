"""The unconnected-trigger rule belongs to the Hub builder only: a run, a test run and the generic hooks never apply it.

A trigger with no outgoing connection is a problem the builder reports for a draft (``TRIGGER_NOT_CONNECTED``), but a
flow that already exists and carries an extra unconnected trigger must still run (the engine starts from the trigger
that fired).

Run with:
    bench --site <site> run-tests --app huf --module huf.ai.flow.tests.test_trigger_rule_scope
"""

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.builder import service
from huf.ai.graph.validation.flow_validation import MODE_PUBLISH, check_runnable, validate_flow
from huf.ai.tools.hub import flow_builder

CODE = "TRIGGER_NOT_CONNECTED"
SCHEDULE = {"kind": "schedule", "config": {"cron": "0 9 * * *", "time_zone": "Asia/Kolkata"}}
END = [{"op": "add_node", "type": "output", "id": "send_morning", "config": {"value": "hi"}}]


def _with_extra_trigger(graph: dict) -> dict:
	"""``graph`` plus a second, unconnected trigger (the shape that used to be rejected at run time)."""
	bad = json.loads(json.dumps(graph))
	bad["nodes"].append({"id": "trigger_extra", "type": "trigger.webhook", "config": {"method": "POST", "secret": "test-webhook-secret-0123456789abcdef"}, "next": None})
	bad["entry"] = [bad["entry"], "trigger_extra"] if isinstance(bad["entry"], str) else [*bad["entry"], "trigger_extra"]
	return bad


class TestTriggerRuleScope(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._made = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self._made:
			frappe.delete_doc("Flow Definition", name, force=True, ignore_permissions=True)
		frappe.db.rollback()

	def _draft(self, title):
		made = service.create_flow_draft(title, ops=END, trigger=SCHEDULE, confirm=True)
		self._made.append(made["flow_id"])
		flow_id = made["flow_id"]
		graph = _with_extra_trigger(json.loads(frappe.db.get_value("Flow Definition", flow_id, "definition_json")))
		frappe.db.set_value("Flow Definition", flow_id, "definition_json", json.dumps(graph))
		return flow_id, graph

	def test_builder_validation_report_flags_the_unconnected_trigger(self):
		flow_id, _ = self._draft("Trigger scope report")
		out = flow_builder.validate_flow_draft(flow_id=flow_id, mode="publish")
		self.assertEqual([i["node_id"] for i in out["issues"] if i["code"] == CODE], ["trigger_extra"])
		self.assertFalse(out["ok"])

	def test_builder_publish_preview_flags_the_unconnected_trigger(self):
		flow_id, _ = self._draft("Trigger scope preview")
		out = flow_builder.preview_flow_publish(flow_id=flow_id)
		self.assertEqual([i["node_id"] for i in out["validation"]["issues"] if i["code"] == CODE], ["trigger_extra"])
		self.assertFalse(out["publishable"])

	def test_generic_validation_does_not_apply_the_rule(self):
		_, graph = self._draft("Trigger scope generic")
		codes = [i.code for i in validate_flow(graph, MODE_PUBLISH, check_people=False).issues]
		self.assertNotIn(CODE, codes)
		self.assertIn(CODE, [i.code for i in validate_flow(graph, MODE_PUBLISH, check_people=False, check_triggers=True).issues])

	def test_check_runnable_accepts_an_extra_unconnected_trigger(self):
		_, graph = self._draft("Trigger scope runnable")
		check_runnable(graph)  # raises when the flow is refused

	def test_create_flow_run_starts_a_flow_with_an_extra_unconnected_trigger(self):
		from huf.ai.flow.engine import create_flow_run

		flow_id, _ = self._draft("Trigger scope run")
		run = create_flow_run(flow_id=flow_id, payload={}, trigger_type="Schedule")
		self.assertTrue(run.name)
		frappe.delete_doc("Agent Flow Run", run.name, force=True, ignore_permissions=True)
