# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T1 bench DB tests: ``run_agent_procedure_run`` on parallel / foreach / cached procedures. No LLM, no network.

Real ORM and real declarative read tools (Get List on ToDo); nothing is faked except the absence of an agent.
Covers the round 6 / 10 evidence: a parallel node yields a Completed run with one step row per visited node and
one linked Agent Tool Call per branch tool (N1), a failing branch fails the run with the branch named, no step
row is left ``Running``, and a read-only procedure answered from cache still shows a step row.

Run with:
  bench --site <site> run-tests --app huf --module huf.huf.doctype.agent_procedure_run.test_procedure_parallel_run_bench
"""

from __future__ import annotations

import json
import unittest

import frappe

from huf.ai.graph.procedure_runtime import ProcedureOutcome, run_agent_procedure_run
from huf.ai.tools.builder import create_agent_tool

TOOLS = ("qa_pdet_list_a", "qa_pdet_list_b")

_LIMITS = {
	"max_nodes": 30, "max_rows": 100, "max_output_bytes": 100000, "max_parallel_calls": 4,
	"max_foreach_iterations": 10, "max_external_calls": 20, "max_writes": 0, "max_wall_time_ms": 20000,
	"fail_closed": True,
}


def _graph(nodes, entry="fan"):
	return {
		"schema_version": "1.0.0", "profile": "procedure", "entry": entry, "nodes": nodes,
		"contract": {
			"input_schema": {"type": "object"}, "output_schema": {}, "applies_when": [],
			"permission_envelope": {"read": [{"doctype": "ToDo"}], "write": [], "http": "none", "code": "none"},
			"limits": dict(_LIMITS),
		},
	}


def _tool(id_, tool_id):
	return {"id": id_, "type": "tool.call", "config": {"tool_id": tool_id, "input": {}}}


def _parallel_graph(*, bad_branch=False):
	second = (
		{"id": "b", "type": "validate", "config": {"assertions": [{"expression": "1 == 2", "code": "ALWAYS_BAD", "message": "branch b refuses"}]}}
		if bad_branch
		else _tool("b", TOOLS[1])
	)
	return _graph(
		[
			{"id": "fan", "type": "parallel", "next": "out", "config": {"branches": [["a"], ["b"]], "join": "all"}},
			_tool("a", TOOLS[0]),
			second,
			{"id": "out", "type": "output", "config": {"value": {"a": {"$from": "a"}}}},
		]
	)


class TestProcedureParallelRun(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		if getattr(frappe.flags, "currently_saving", None) is None:
			frappe.flags.currently_saving = []
		for name in TOOLS:
			if not frappe.db.exists("Agent Tool Function", name):
				create_agent_tool(tool_name=name, description="QA list fixture", types="Get List", reference_doctype="ToDo", confirm=True)
		frappe.db.commit()
		cls._created = []

	@classmethod
	def tearDownClass(cls):
		for doctype, name in reversed(cls._created):
			if doctype == "Agent Procedure Run":
				cls._drop_tool_calls(name)
			if frappe.db.exists(doctype, name):
				frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		for name in TOOLS:
			if frappe.db.exists("Agent Tool Function", name):
				frappe.delete_doc("Agent Tool Function", name, force=True, ignore_permissions=True)
		frappe.db.commit()

	@staticmethod
	def _drop_tool_calls(run_name):
		for name in frappe.get_all("Agent Tool Call", filters={"agent_procedure_run": run_name}, pluck="name"):
			frappe.delete_doc("Agent Tool Call", name, force=True, ignore_permissions=True)

	def _procedure(self, graph):
		proc = frappe.get_doc(
			{
				"doctype": "Agent Procedure", "procedure_id": frappe.generate_hash(length=10),
				"procedure_name": "QA parallel det", "status": "Active",
				"definition_json": frappe.as_json(graph),
			}
		)
		proc.insert(ignore_permissions=True)
		self._created.append(("Agent Procedure", proc.name))
		return proc

	def _run(self, proc, payload=None):
		run = frappe.get_doc({"doctype": "Agent Procedure Run", "procedure": proc.name, "input_payload": json.dumps(payload or {})})
		run.insert(ignore_permissions=True)
		self._created.append(("Agent Procedure Run", run.name))
		# The run name is a recycled series; drop tool calls a previous session left under the same name.
		self._drop_tool_calls(run.name)
		frappe.db.commit()
		outcome = run_agent_procedure_run(run.name)
		run.reload()
		return run, outcome

	def test_parallel_node_completes_with_step_rows_and_linked_tool_calls(self):
		run, outcome = self._run(self._procedure(_parallel_graph()))
		self.assertEqual(outcome.status, ProcedureOutcome.SUCCESS, outcome.error)
		self.assertEqual(run.status, "Completed")
		by_node = {row.node_id: row for row in run.steps}
		self.assertEqual(set(by_node), {"fan", "a", "b", "out"})
		self.assertTrue(all(row.status == "Completed" for row in run.steps))
		calls = frappe.get_all("Agent Tool Call", filters={"agent_procedure_run": run.name}, fields=["tool", "status"])
		self.assertEqual(sorted(c.tool for c in calls), sorted(TOOLS))
		self.assertTrue(all(c.status == "Completed" for c in calls), calls)

	def test_failing_branch_fails_the_run_and_names_the_branch(self):
		run, outcome = self._run(self._procedure(_parallel_graph(bad_branch=True)))
		self.assertEqual(outcome.status, ProcedureOutcome.FAILED)
		self.assertEqual(run.status, "Failed")
		self.assertIn("branch 1", run.error)
		self.assertIn("ALWAYS_BAD", run.error)
		self.assertNotIn("Running", {row.status for row in run.steps}, "no step may be left Running")
		self.assertTrue(any(row.node_id == "b" and row.status == "Failed" for row in run.steps))

	def test_failed_foreach_step_row_is_not_left_running(self):
		graph = _graph(
			[
				{"id": "loop", "type": "foreach", "next": "out", "config": {
					"items": {"$from": "input.rows"}, "item_var": "item", "body": ["chk"], "max_iterations": 5,
					"on_item_error": "fail", "collect": {"$from": "chk"}}},
				{"id": "chk", "type": "validate", "config": {"assertions": [
					{"expression": "1 == 2", "code": "ITEM_BAD", "message": "item refused"}]}},
				{"id": "out", "type": "output", "config": {"value": {"$from": "loop"}}},
			],
			entry="loop",
		)
		run, outcome = self._run(self._procedure(graph), {"rows": [1, 2]})
		self.assertEqual(outcome.status, ProcedureOutcome.FAILED)
		self.assertEqual(run.status, "Failed")
		# FINAL.md lists a foreach step row ending in Running as an open Low finding. Not reproducible with a failing
		# validate body on this branch (this passes); kept as the regression guard for that shape.
		self.assertNotIn("Running", {row.status for row in run.steps}, [(r.node_id, r.status) for r in run.steps])

	def test_read_only_repeat_is_a_cache_hit_with_a_visible_step_row(self):
		proc = self._procedure(_parallel_graph())
		self.assertTrue(proc.is_read_only)
		first, _ = self._run(proc, {"k": 1})
		self.assertEqual(first.status, "Completed")
		second, outcome = self._run(proc, {"k": 1})
		self.assertEqual(outcome.status, ProcedureOutcome.SUCCESS)
		self.assertEqual(second.status, "Completed")
		self.assertTrue(json.loads(second.intermediate_outputs).get("__cache_hit__"))
		self.assertEqual([(r.node_id, r.node_type) for r in second.steps], [("__cache_hit__", "cache_hit")])
		other, _ = self._run(proc, {"k": 2})  # different input: executes for real
		self.assertEqual(len(other.steps), 4)


if __name__ == "__main__":
	unittest.main()
