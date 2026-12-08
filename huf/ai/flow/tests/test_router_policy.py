import unittest
from unittest.mock import Mock, patch

from huf.ai.decision.types import DecisionAnswer, DecisionResponse, DecisionStatus, QuestionKind
from huf.ai.flow.nodes.routing import router_decision as rd
from huf.ai.flow.nodes.routing import router_policy as rp

DECISION = {
	"policy": "pol-1",
	"candidates": [{"node_id": "billing", "label": "Billing"}, {"node_id": "shipping", "label": "Shipping"}],
	"uncertain_next": "review",
}


def _ok(value, confidence=0.9):
	return DecisionResponse(
		status=DecisionStatus.SUCCESS,
		answers={"q": DecisionAnswer("q", QuestionKind.SELECT, value, confidence=confidence)},
	)


class TestRouterPolicy(unittest.TestCase):
	def run_node(self, enabled, response=None):
		router = Mock(return_value=response)
		with patch.object(rp, "runtime_enabled", return_value=enabled), patch(
			"huf.ai.decision.ops.flow_adapter.make_flow_decision_router", return_value=router
		):
			out = rd.exec_router_decision(Mock(), {"id": "r"}, {"decision": DECISION}, {}, None)
		return out, router

	def test_kill_switch_off_follows_uncertain_and_skips_policy(self):
		out, router = self.run_node(False, _ok("billing"))
		self.assertEqual((out["next_node_id"], out["output"]["reason"]), ("review", rp.SWITCH_OFF_REASON))
		router.assert_not_called()

	def test_switch_on_routes_to_selected(self):
		out, router = self.run_node(True, _ok("shipping"))
		self.assertEqual(out["next_node_id"], "shipping")
		router.assert_called_once()

	def test_switch_on_failure_routes_uncertain(self):
		out, _ = self.run_node(True, DecisionResponse(status=DecisionStatus.FAILED, error_code="boom"))
		self.assertEqual((out["next_node_id"], out["output"]["reason"]), ("review", "boom"))

	def test_unreadable_switch_fails_closed(self):
		with patch("frappe.db.get_single_value", side_effect=RuntimeError):
			self.assertFalse(rp.runtime_enabled())


class TestRouterPolicyBranches(unittest.TestCase):
	def run_node(self, response):
		router = Mock(return_value=response)
		with patch.object(rp, "runtime_enabled", return_value=True), patch(
			"huf.ai.decision.ops.flow_adapter.make_flow_decision_router", return_value=router
		):
			return rd.exec_router_decision(Mock(), {"id": "r"}, {"decision": DECISION}, {}, None)

	def test_choice_maps_to_branch_by_label(self):
		out = self.run_node(_ok("billing "))
		self.assertEqual(out["next_node_id"], "billing")
		out = self.run_node(_ok("Shipping"))
		self.assertEqual(out["next_node_id"], "shipping")

	def test_unknown_choice_takes_fallback(self):
		out = self.run_node(_ok("refund"))
		self.assertEqual(out["next_node_id"], "review")

	def test_trace_in_output(self):
		trace = self.run_node(_ok("shipping"))["output"]["decision_trace"]
		self.assertEqual(trace["policy"], "pol-1")
		self.assertEqual(trace["outcome"], "answered")
		self.assertEqual(trace["answers"][0]["value"], "shipping")
