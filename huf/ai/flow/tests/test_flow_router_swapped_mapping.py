"""A saved branch mapping wins over a step id that equals the policy answer, end to end through the Flow engine.

Run with:
    bench --site <site> run-tests --app huf --module huf.ai.flow.tests.test_flow_router_swapped_mapping
"""

from unittest.mock import Mock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.decision.types import DecisionAnswer, DecisionResponse, DecisionStatus, QuestionKind
from huf.ai.flow import api as flow_api
from huf.ai.flow.engine import create_flow_run
from huf.ai.flow.engine import run_flow as engine_run_flow
from huf.ai.flow.nodes.routing import router_policy as rp

SECRET = "test-webhook-secret-0123456789abcdef"


def _terminal(node_id):
	return {"id": node_id, "type": "output", "config": {"value": node_id}}


class TestRouterSwappedMapping(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.flow_ids = []
		self.run_names = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self.run_names:
			if frappe.db.exists("Agent Flow Run", name):
				frappe.delete_doc("Agent Flow Run", name, ignore_permissions=True, force=True)
		for name in self.flow_ids:
			if frappe.db.exists("Flow Definition", name):
				frappe.delete_doc("Flow Definition", name, ignore_permissions=True, force=True)
		frappe.db.commit()

	def _definition(self):
		decision = {
			"policy": "pol-swap",
			# Labels are the policy answers; the targets are swapped against the step ids.
			"candidates": [{"node_id": "sales", "label": "billing"}, {"node_id": "billing", "label": "sales"}],
			"uncertain_next": "review",
		}
		options = [{"label": n, "node_id": n, "expression": "False"} for n in ("billing", "sales")]
		return {
			"schema_version": "1.0.0",
			"profile": "flow",
			"fingerprint": "0" * 64,
			"entry": "start",
			"nodes": [
				{"id": "start", "type": "trigger.webhook", "config": {"method": "POST", "secret": SECRET}, "next": "route"},
				{"id": "route", "type": "router.decision", "config": {"options": options, "default": "review", "decision": decision}},
				_terminal("billing"),
				_terminal("sales"),
				_terminal("review"),
			],
			"contract": {
				"input_schema": {"type": "object"},
				"output_schema": {"type": "object"},
				"applies_when": [],
				"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
				"limits": {
					"max_nodes": 20, "max_rows": 1000, "max_output_bytes": 100_000, "max_parallel_calls": 1,
					"max_foreach_iterations": 1, "max_external_calls": 5, "max_writes": 0,
					"max_wall_time_ms": 5000, "fail_closed": True,
				},
			},
		}

	def _run_with_answer(self, answer):
		flow_id = f"_test-flow-swap-{frappe.generate_hash(length=8)}"
		saved = flow_api.save_flow_definition(flow_id, self._definition())
		self.flow_ids.append(saved["flow_id"])
		flow_run = create_flow_run(flow_id=flow_id, payload={}, trigger_type="Webhook")
		self.run_names.append(flow_run.name)
		response = DecisionResponse(
			status=DecisionStatus.SUCCESS,
			answers={"q": DecisionAnswer("q", QuestionKind.SELECT, answer, confidence=0.95)},
		)
		with patch.object(rp, "runtime_enabled", return_value=True), patch(
			"huf.ai.decision.ops.flow_adapter.make_flow_decision_router", return_value=Mock(return_value=response)
		):
			engine_run_flow(flow_run.name)
		flow_run.reload()
		return flow_run

	def test_billing_answer_follows_saved_mapping_to_sales(self):
		self.assertEqual(self._run_with_answer("billing").current_node_id, "sales")

	def test_sales_answer_follows_saved_mapping_to_billing(self):
		self.assertEqual(self._run_with_answer("sales").current_node_id, "billing")
