"""Backend end-to-end journey for the Decision Runtime (lane L10).

Runs in-process on a bench site with the zero-network ``fake`` backend:
policy create -> validate -> publish -> run (Playground) -> call recorded ->
replay against a re-published version -> flow router mapping -> secret hygiene.
Surfaces that other lanes deliver (decide-tool agent binding, router node,
eval runs, REST v1) are covered by ``test_surfaces_e2e`` and ``test_rest_v1_live``
and skip with a reason until their lane lands.

Run: bench --site <site> run-tests --app huf --module huf.ai.decision.tests.e2e.test_decision_journey
"""

from __future__ import annotations

import json
import uuid

import frappe

from huf.ai.decision import api
from huf.ai.decision.flow_router import resolve_decision_route
from huf.ai.decision.tests.test_api import DecisionAPITestBase
from huf.ai.decision.types import DecisionAnswer, DecisionResponse, DecisionStatus, QuestionKind


class TestDecisionJourney(DecisionAPITestBase):
	def _stateful_policy(self):
		"""A published policy that stores its input state, so its calls can be replayed."""
		definition = self._definition(f"e2e-{uuid.uuid4().hex[:6]}")
		definition["store_state"] = True
		policy = frappe.get_doc({
			"doctype": "Decision Policy",
			"policy_name": f"E2E Journey {uuid.uuid4().hex[:8]}",
			"purpose": "Tool Selection",
			"default_model": self.decision_model.name,
			"enabled": 1,
			"definition_json": frappe.as_json(definition),
		}).insert(ignore_permissions=True)
		policy.publish_version()
		self.addCleanup(self._drop_policy, policy.name)
		return policy

	@staticmethod
	def _drop_policy(name: str) -> None:
		frappe.set_user("Administrator")
		frappe.db.set_value("Decision Policy", name, "current_version", None, update_modified=False)
		for call in frappe.get_all("Decision Call", filters={"policy": name}, pluck="name"):
			frappe.delete_doc("Decision Call", call, ignore_permissions=True, ignore_missing=True, force=True)
		for version in frappe.get_all("Decision Policy Version", filters={"policy": name}, pluck="name"):
			frappe.delete_doc("Decision Policy Version", version, ignore_permissions=True, ignore_missing=True)
		frappe.delete_doc("Decision Policy", name, ignore_permissions=True, ignore_missing=True)

	def test_validate_publish_run_replay(self):
		definition = self._definition(f"e2e-{uuid.uuid4().hex[:6]}")
		self.assertTrue(api.validate_policy_definition(json.dumps(definition)))

		policy = self._stateful_policy()
		frappe.set_user(self.run_only_user)
		result = api.run_decision(policy=policy.name, state=json.dumps({"x": 1}), origin_type="Playground")
		frappe.set_user("Administrator")
		self.assertEqual(result["status"], "success")
		call_name = result["decision_call"]
		call = frappe.get_doc("Decision Call", call_name)
		self.assertEqual(call.origin_type, "Playground")
		self.assertEqual(json.loads(call.state_snapshot), {"state": {"x": 1}})

		second = frappe.get_doc("Decision Policy", policy.name).publish_version()
		version = getattr(second, "name", second)
		replay = api.replay_policy(decision_call=call_name, target_policy_version=version)
		self.assertEqual(replay["result"]["status"], "success")
		replay_call = replay["replay_decision_call"]
		self.assertTrue(replay_call)
		self.assertNotEqual(replay_call, call_name)
		self.assertEqual(frappe.db.get_value("Decision Call", replay_call, "policy"), policy.name)

	def test_replay_refuses_a_call_without_stored_state(self):
		# The default test policy does not store state, so its calls cannot be replayed.
		result = self._run_a_call(user=self.run_only_user)
		call = frappe.get_doc("Decision Call", result["decision_call"])
		self.assertFalse(call.state_snapshot)
		with self.assertRaises(frappe.ValidationError) as ctx:
			api.replay_policy(decision_call=call.name, target_policy_version=self.published_version)
		self.assertIn("store_state", str(ctx.exception))

	def test_get_call_roundtrip_hides_secrets(self):
		result = self._run_a_call(user=self.run_only_user)
		frappe.set_user(self.run_only_user)
		blob = json.dumps(api.get_decision_call(result["decision_call"]), default=str)
		frappe.set_user("Administrator")
		self.assertNotIn("test-secret-key", blob)
		self.assertNotIn("sk-", blob)

	def test_router_maps_failure_to_the_fallback_branch(self):
		bad = DecisionResponse(status=DecisionStatus.FAILED, answers={}, error_code="boom")
		out = resolve_decision_route(bad, candidate_node_ids={"a", "b"}, uncertain_next="fallback")
		self.assertEqual(out["next_node_id"], "fallback")
		self.assertEqual(out["status"], "uncertain")
		self.assertEqual(out["reason"], "boom")

	def test_router_label_mapping_wins_when_labels_are_swapped(self):
		# N9: the policy answers with a branch label; the label map, not the step id order,
		# decides where it goes. Labels are deliberately crossed with the step ids.
		labels = {"Billing": "step_b", "Support": "step_a"}
		nodes = {"step_a", "step_b"}
		for answer, expected in (("Billing", "step_b"), ("support", "step_a")):
			response = DecisionResponse(
				status=DecisionStatus.SUCCESS,
				answers={"q1": DecisionAnswer(question_id="q1", kind=QuestionKind.SELECT, value=answer, confidence=0.9)},
			)
			out = resolve_decision_route(
				response, candidate_node_ids=nodes, uncertain_next="fallback", branch_labels=labels
			)
			self.assertEqual((out["status"], out["next_node_id"]), ("success", expected))
		unknown = DecisionResponse(
			status=DecisionStatus.SUCCESS, answers={"q1": DecisionAnswer(question_id="q1", kind=QuestionKind.SELECT, value="Sales", confidence=0.9)}
		)
		out = resolve_decision_route(unknown, candidate_node_ids=nodes, uncertain_next="fallback", branch_labels=labels)
		self.assertEqual((out["status"], out["next_node_id"]), ("uncertain", "fallback"))
