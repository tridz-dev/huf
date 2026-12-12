"""Run-linkage and trace tests for the decide tool and surface helpers (lane L4)."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from huf.ai.decision import binding, decide_tool
from huf.ai.decision.agent_surfaces.trace import SURFACE_KEYS, build_decision_trace
from huf.ai.decision.decide_tool import _PolicyShape, run_decide
from huf.ai.decision.decide_tool.tool import _make_origin, tool_slug
from huf.ai.decision.types import (
	DecisionAnswer,
	DecisionIdentity,
	DecisionOrigin,
	DecisionResponse,
	DecisionStatus,
	DecisionUsage,
	QuestionKind,
	ServiceResult,
)

TRACE_KEYS = {
	"decision_call", "policy", "policy_version", "surface", "mode", "outcome",
	"answers", "deployment", "latency_ms", "cost", "error_code",
}  # fmt: skip
SURFACES = set(SURFACE_KEYS.values())


def _agent(mode="Enforce"):
	row = SimpleNamespace(surface="Agent Tool", policy="triage", mode=mode, enabled=1, priority=100, latency_budget_ms=None)
	return SimpleNamespace(name="AGT-1", decision_bindings=[row])


def _ok_result():
	response = DecisionResponse(
		status=DecisionStatus.SUCCESS,
		answers={"q1": DecisionAnswer("q1", QuestionKind.JUDGE, 0.9, confidence=0.8)},
		identity=DecisionIdentity(deployment="clef-flash-prod"),
		usage=DecisionUsage(measured_cost=0.00012),
		latency_ms=84.2,
	)
	return ServiceResult(status=DecisionStatus.SUCCESS, response=response, decision_call="DC-0001")


class TestTrace(unittest.TestCase):
	def test_answered_trace_matches_contract_shape(self):
		trace = build_decision_trace(policy="triage", surface="Agent Tool", mode="Enforce", result=_ok_result(), policy_version=3)
		self.assertEqual(set(trace), TRACE_KEYS)
		self.assertEqual(trace["surface"], "agent_tool")
		self.assertEqual(trace["mode"], "enforce")
		self.assertEqual(trace["outcome"], "answered")
		self.assertEqual(trace["decision_call"], "DC-0001")
		self.assertEqual(trace["deployment"], "clef-flash-prod")
		self.assertEqual(trace["latency_ms"], 84)
		self.assertEqual(trace["answers"], [{"question": "q1", "value": 0.9, "confidence": 0.8}])
		self.assertIsNone(trace["error_code"])
		json.dumps(trace)

	def test_every_surface_maps_to_contract_key(self):
		self.assertEqual(len(SURFACE_KEYS), 11)
		self.assertEqual(len(SURFACES), 11)

	def test_shadow_trace_hides_answers(self):
		trace = build_decision_trace(policy="p", surface="Tool Selection", mode="Shadow", result=_ok_result(), reveal_answers=False)
		self.assertEqual(trace["answers"], [])
		self.assertEqual(trace["mode"], "shadow")

	def test_error_and_blocked_outcomes(self):
		failed = ServiceResult(status=DecisionStatus.TIMEOUT)
		trace = build_decision_trace(policy="p", surface="RAG Filter", mode="Advise", result=failed)
		self.assertEqual(trace["outcome"], "error")
		self.assertIsNotNone(trace["error_code"])
		blocked = build_decision_trace(policy="p", surface="Input Guardrail", mode="Enforce", result=_ok_result(), blocked=True)
		self.assertEqual(blocked["outcome"], "blocked")


class TestDecideToolRecording(unittest.TestCase):
	def test_origin_records_agent_run_and_conversation(self):
		origin = _make_origin(SimpleNamespace(name="AGT-1"), "CONV-1", "RUN-1")
		self.assertEqual((origin.agent, origin.agent_run, origin.conversation), ("AGT-1", "RUN-1", "CONV-1"))

	def test_origin_falls_back_to_current_run_flag(self):
		with patch.object(frappe, "flags", SimpleNamespace(huf_current_agent_run_id="RUN-FLAG")), patch.object(
			frappe, "session", SimpleNamespace(user="u@x")
		):
			origin = _make_origin(SimpleNamespace(name="AGT-1"), "CONV-1", None)
		self.assertEqual(origin.agent_run, "RUN-FLAG")

	def test_run_decide_passes_origin_and_returns_trace(self):
		origin = DecisionOrigin(origin_type="Agent Run", agent="AGT-1", agent_run="RUN-1", conversation="CONV-1")
		with (
			patch.object(decide_tool, "_policy_shape", return_value=_PolicyShape(False, 0)),
			patch("huf.ai.decision.decide_tool.service.run_policy", return_value=_ok_result()) as run_policy,
			patch("huf.ai.decision.decide_tool.policy_version_number", return_value=3),
			patch("huf.ai.decision.decide_tool.emit_trace") as emit,
		):
			result = run_decide(_agent(), policy="triage", state="x", origin=origin)
		self.assertEqual(run_policy.call_args.kwargs["origin"].agent_run, "RUN-1")
		self.assertEqual(run_policy.call_args.kwargs["origin"].conversation, "CONV-1")
		trace = result["decision_trace"]
		self.assertEqual(set(trace), TRACE_KEYS)
		self.assertEqual((trace["decision_call"], trace["policy_version"], trace["surface"]), ("DC-0001", 3, "agent_tool"))
		emit.assert_called_once()

	def test_shadow_result_has_no_answers_in_trace(self):
		with (
			patch.object(decide_tool, "_policy_shape", return_value=_PolicyShape(False, 0)),
			patch("huf.ai.decision.decide_tool.service.run_policy", return_value=_ok_result()),
			patch("huf.ai.decision.decide_tool.emit_trace"),
		):
			result = run_decide(_agent("Shadow"), policy="triage", state="x", origin=DecisionOrigin(origin_type="Agent Run"))
		self.assertEqual(result["status"], "shadow")
		self.assertEqual(result["decision_trace"]["answers"], [])
		self.assertIsNone(result["answer"])

	def test_policy_tool_slug(self):
		self.assertEqual(tool_slug("Route Ticket-v2"), "decide_route_ticket_v2")


class TestBindingModule(unittest.TestCase):
	def test_run_surface_never_raises_and_returns_no_decision_on_failure(self):
		with patch("frappe.get_cached_doc", side_effect=RuntimeError("boom")):
			result = binding.run_surface(
				"Tool Selection", agent="AGT-1", state={}, candidates=["a"], agent_run="RUN-1", conversation="C-1"
			)
		self.assertIsNone(result.decision)
		self.assertIsNone(result.trace)


if __name__ == "__main__":
	unittest.main()
