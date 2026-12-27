# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""A failed self-routed step (handoff, wait, condition, router.*, split) keeps its own error and follows on_error (Q-52).

Pure unittest on the executor: no frappe, no bench.
"""

from __future__ import annotations

import unittest

from huf.ai.graph.error_copy import describe_run_error
from huf.ai.graph.executor import (
	ExecutionResult,
	GraphContext,
	GraphExecutor,
	GraphProgram,
	NodeSpec,
	Outcome,
	PinnedVersion,
	RoutingMode,
)

ERROR = "No open conversation was found to hand to a person"


def _program(on_error: str | None, routing: str = RoutingMode.SELF_ROUTED) -> GraphProgram:
	h = {"id": "h", "type": "handoff", "next": "after"}
	if on_error:
		h["on_error"] = on_error
	raw = {
		"h": h,
		"after": {"id": "after", "type": "end"},
		"err": {"id": "err", "type": "end"},
	}
	nodes = {
		"h": NodeSpec(id="h", type="handoff", routing=routing, raw=h),
		"after": NodeSpec(id="after", type="end", routing=RoutingMode.TERMINAL, raw=raw["after"]),
		"err": NodeSpec(id="err", type="end", routing=RoutingMode.TERMINAL, raw=raw["err"]),
	}
	return GraphProgram(PinnedVersion.pin({"nodes": raw, "entry": "h"}), nodes, "h")


def _run(program: GraphProgram, outcome: Outcome) -> ExecutionResult:
	handlers = {"handoff": lambda *_: outcome, "end": lambda *_: Outcome.succeeded()}
	return GraphExecutor(program, handlers).execute(GraphContext({}))


class TestSelfRoutedFailure(unittest.TestCase):
	def test_failed_step_follows_on_error(self):
		result = _run(_program("err"), Outcome.failed(ERROR))
		self.assertEqual(result.status, ExecutionResult.SUCCESS)
		self.assertEqual(result.completed_nodes, ["h", "err"])

	def test_failed_step_without_on_error_keeps_its_error(self):
		result = _run(_program(None), Outcome.failed(ERROR))
		self.assertEqual(result.status, ExecutionResult.FAILED)
		self.assertIn(ERROR, result.error)
		self.assertNotIn("did not resolve a successor", result.error)
		self.assertEqual(describe_run_error(result.error, {"h": "Hand to a person"}), f"Hand to a person failed: {ERROR}")

	def test_optional_mode_failure_follows_on_error(self):
		result = _run(_program("err", RoutingMode.SELF_ROUTED_OPTIONAL), Outcome.failed(ERROR))
		self.assertEqual(result.completed_nodes, ["h", "err"])

	def test_success_without_successor_still_a_routing_error(self):
		result = _run(_program("err"), Outcome.succeeded())
		self.assertEqual(result.status, ExecutionResult.FAILED)
		self.assertIn("did not resolve a successor", result.error)

	def test_success_with_successor_unchanged(self):
		result = _run(_program("err"), Outcome.succeeded(next_node_id="after"))
		self.assertEqual(result.completed_nodes, ["h", "after"])

	def test_failed_step_that_names_a_successor_keeps_it(self):
		result = _run(_program("err"), Outcome.failed(ERROR, next_node_id="after"))
		self.assertEqual(result.completed_nodes, ["h", "after"])


if __name__ == "__main__":
	unittest.main()
