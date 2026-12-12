# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T1 bench tests: Flow profile validation against the real node registry and the real Agent Settings flag.

The T0 twin (test_graph_validator_profiles_pure.py) stubs the registry and the flag; this one reads both from the
site, so a registry or settings regression shows up. No LLM, no network. The flag is restored with addCleanup.

Run with:
  bench --site <site> run-tests --app huf --module huf.ai.graph.tests.test_flow_branches_bench
"""

from __future__ import annotations

import unittest

import frappe

from huf.ai.graph.tests.test_graph_validator import _graph, _node, _validate

FLAG = "flow_parallel_enabled"


def _set_flag(value: int) -> None:
	frappe.db.set_single_value("Agent Settings", FLAG, value)
	frappe.clear_cache(doctype="Agent Settings")


def _pass(i):
	return _node(i, "transform", {"op": "coalesce", "input": {"values": [1]}})


def _parallel_flow(member=None):
	nodes = [
		_node("fan", "parallel", {"branches": [["a"], ["b"]], "join": "all"}, next_="emit"),
		member or _pass("a"),
		_pass("b"),
		_node("emit", "output", {"value": {}}),
	]
	return _graph(nodes, "fan", profile="flow")


def _loop_flow(**extra):
	cfg = {"items": {"$from": "seed"}, "item_var": "x", "body": ["t"], "collect": {"$from": "t"},
		"max_iterations": 5, "on_item_error": "fail", **extra}
	nodes = [
		_node("seed", "transform", {"op": "coalesce", "input": {"values": [1]}}, next_="each"),
		_node("each", "foreach", cfg, next_="emit"),
		_pass("t"),
		_node("emit", "output", {"value": {}}),
	]
	return _graph(nodes, "seed", profile="flow")


def _codes(result):
	return [e.code for e in result.errors]


class TestFlowBranchesOnSite(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(self._restore, frappe.db.get_single_value("Agent Settings", FLAG))

	@staticmethod
	def _restore(original):
		_set_flag(int(original or 0))
		frappe.db.commit()

	def test_agent_run_valid_under_flow_profile(self):
		# The test test_graph_validator skips without a site; this is its on-site run.
		nodes = [_node("ask", "agent.run", {"agent": "a", "prompt": "p"}, next_="emit"), _node("emit", "output", {"value": {}})]
		result = _validate(_graph(nodes, "ask", profile="flow"), "flow")
		self.assertTrue(result.ok, [str(e) for e in result.errors])

	def test_flow_parallel_node_follows_the_setting(self):
		_set_flag(0)
		self.assertEqual(_codes(_validate(_parallel_flow(), "flow")), ["PROFILE_VIOLATION"])
		_set_flag(1)
		result = _validate(_parallel_flow(), "flow")
		self.assertTrue(result.ok, [str(e) for e in result.errors])

	def test_unsafe_branch_member_refused_when_enabled(self):
		_set_flag(1)
		member = _node("a", "agent.run", {"agent": "a", "prompt": "p"})
		result = _validate(_parallel_flow(member), "flow")
		self.assertEqual(_codes(result), ["PARALLEL_BRANCH_UNSAFE"])

	def test_parallel_loop_follows_the_setting_and_bounds(self):
		_set_flag(0)
		self.assertEqual(_codes(_validate(_loop_flow(mode="parallel"), "flow")), ["PARALLEL_DISABLED"])
		_set_flag(1)
		for conc in (1, 4, 10):
			result = _validate(_loop_flow(mode="parallel", max_concurrency=conc), "flow")
			self.assertTrue(result.ok, (conc, [str(e) for e in result.errors]))
		self.assertFalse(_validate(_loop_flow(mode="parallel", max_concurrency=11), "flow").ok)

	def test_sequential_loop_never_needs_the_setting(self):
		_set_flag(0)
		self.assertTrue(_validate(_loop_flow(mode="sequential"), "flow").ok)
		self.assertTrue(_validate(_loop_flow(), "flow").ok)

	def test_procedure_profile_ignores_the_setting_for_parallel_nodes(self):
		for flag in (0, 1):
			_set_flag(flag)
			graph = _parallel_flow()
			graph["profile"] = "procedure"
			self.assertTrue(_validate(graph, "procedure").ok, flag)

	def test_flow_condition_branches_route_to_distinct_targets(self):
		nodes = [
			_node("c", "condition", {"expression": 'input["n"] > 0', "on_true": "yes", "on_false": "no"}),
			_node("yes", "output", {"value": "p"}),
			_node("no", "output", {"value": "n"}),
		]
		self.assertTrue(_validate(_graph(nodes, "c", profile="flow"), "flow").ok)
		nodes[0]["config"]["on_false"] = "ghost"
		self.assertFalse(_validate(_graph(nodes, "c", profile="flow"), "flow").ok)


if __name__ == "__main__":
	unittest.main()
