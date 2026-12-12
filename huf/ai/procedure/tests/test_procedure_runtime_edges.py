# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T0 edge cases for ``execute_procedure`` and the read-only result cache (no site, no LLM, no sleeps).

Complements test_procedure_runtime.py: loops at their bounds with data flowing into ``collect``, error routing,
recovery modes of write steps (exactly-2-attempts retry, compensation with a templated input), validate failure
payloads, the output budget at its exact boundary, and cache-key scoping. Randomness is seeded.

Run with:
  python -m pytest huf/ai/procedure/tests/test_procedure_runtime_edges.py
"""

from __future__ import annotations

import json
import random
import sys
import types
import unittest
from unittest.mock import patch

from huf.ai.graph import cache as procedure_cache
from huf.ai.graph.executor import PinnedVersion
from huf.ai.graph.procedure_runtime import ProcedureOutcome, execute_procedure
from huf.ai.procedure.tests.test_procedure_runtime import FakeInvoker, _contract, _FakeCache

SEED = 1337


def _pin(graph):
	return PinnedVersion.pin(graph)


def _graph(nodes, entry, **limits):
	return {
		"schema_version": "1.0.0", "profile": "procedure", "entry": entry,
		"contract": _contract(**limits), "nodes": nodes,
	}


def _foreach_graph(*, max_iterations=10, contract_cap=100, on_item_error="fail", body_op=None):
	body = {"id": "body", "type": "transform", "config": {"op": "coalesce", "input": {"values": [{"$from": "foreach.item"}]}}}
	if body_op:
		body = body_op
	return _graph(
		[
			{
				"id": "loop", "type": "foreach", "next": "out",
				"config": {
					"items": {"$from": "input.rows"}, "item_var": "item", "index_var": "index", "body": ["body"],
					"max_iterations": max_iterations, "on_item_error": on_item_error, "collect": {"$from": "body"},
				},
			},
			body,
			{"id": "out", "type": "output", "config": {"value": {"$from": "loop"}}},
		],
		"loop",
		max_foreach_iterations=contract_cap,
	)


def _run(graph, payload=None, invoker=None, **kw):
	return execute_procedure(_pin(graph), payload or {}, tool_invoker=invoker or FakeInvoker({}), **kw)


class TestForeachBounds(unittest.TestCase):
	def test_empty_list_gives_empty_collect_and_success(self):
		out = _run(_foreach_graph(), {"rows": []})
		self.assertEqual((out.status, out.output), (ProcedureOutcome.SUCCESS, []))

	def test_missing_and_non_list_items_are_treated_as_empty_characterisation(self):
		# A scalar/None/dict where a list was expected quietly yields [] instead of failing. Characterised, not endorsed.
		for rows in (None, "abc", 5, {"a": 1}):
			out = _run(_foreach_graph(), {"rows": rows})
			self.assertEqual((out.status, out.output), (ProcedureOutcome.SUCCESS, []), repr(rows))

	def test_exactly_at_node_cap_ok_one_over_fails(self):
		rows = list(range(5))
		ok = _run(_foreach_graph(max_iterations=5), {"rows": rows})
		self.assertEqual(ok.output, rows)
		bad = _run(_foreach_graph(max_iterations=5), {"rows": rows + [5]})
		self.assertEqual(bad.status, ProcedureOutcome.FAILED)
		self.assertIn("max_iterations (5)", bad.error)
		self.assertEqual(bad.node_id, "loop")

	def test_contract_cap_lower_than_node_cap_wins(self):
		out = _run(_foreach_graph(max_iterations=50, contract_cap=3), {"rows": [1, 2, 3, 4]})
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("(3)", out.error)
		self.assertEqual(_run(_foreach_graph(max_iterations=50, contract_cap=3), {"rows": [1, 2, 3]}).status, "success")

	def test_collect_preserves_order_and_data_flows_from_each_item(self):
		rng = random.Random(SEED)
		rows = [rng.randint(0, 1000) for _ in range(25)]
		out = _run(_foreach_graph(max_iterations=50), {"rows": rows})
		self.assertEqual(out.output, rows)

	def test_item_index_variable_is_available(self):
		body = {"id": "body", "type": "transform", "config": {"op": "coalesce", "input": {"values": [{"$from": "foreach.index"}]}}}
		out = _run(_foreach_graph(body_op=body), {"rows": ["a", "b", "c"]})
		self.assertEqual(out.output, [0, 1, 2])

	def test_tool_per_item_failure_fails_or_skips_by_policy(self):
		body = {"id": "body", "type": "tool.call", "config": {"tool_id": "pick", "input": {"v": {"$from": "foreach.item"}}}}

		def pick(args):
			return args["v"] * 2

		failing = FakeInvoker({})  # tool missing: every item fails
		out = _run(_foreach_graph(body_op=body), {"rows": [1, 2]}, failing)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("item 0 failed", out.error)
		self.assertEqual(len(failing.calls), 1)  # stops at the first failing item
		skipped = _run(_foreach_graph(body_op=body, on_item_error="skip"), {"rows": [1, 2]}, failing)
		self.assertEqual((skipped.status, skipped.output), (ProcedureOutcome.SUCCESS, []))
		good = _run(_foreach_graph(body_op=body), {"rows": [1, 2, 3]}, FakeInvoker({"pick": pick}))
		self.assertEqual(good.output, [2, 4, 6])


class TestNestedParallelInForeach(unittest.TestCase):
	def _graph(self):
		return _graph(
			[
				{"id": "loop", "type": "foreach", "next": "out", "config": {
					"items": {"$from": "input.rows"}, "item_var": "item", "body": ["fan"],
					"max_iterations": 10, "on_item_error": "fail", "collect": {"$from": "ta"}}},
				{"id": "fan", "type": "parallel", "config": {"branches": [["ta"], ["tb"]], "join": "all"}},
				{"id": "ta", "type": "tool.call", "config": {"tool_id": "tool_a", "input": {"v": {"$from": "foreach.item"}}}},
				{"id": "tb", "type": "tool.call", "config": {"tool_id": "tool_b", "input": {"v": {"$from": "foreach.item"}}}},
				{"id": "out", "type": "output", "config": {"value": {"$from": "loop"}}},
			],
			"loop",
		)

	def _invoker(self):
		return FakeInvoker({"tool_a": lambda a: f"A{a['v']}", "tool_b": lambda a: f"B{a['v']}"})

	def test_each_item_runs_both_branches(self):
		inv = self._invoker()
		out = _run(self._graph(), {"rows": [1, 2, 3]}, inv, inline_parallel=True)
		self.assertEqual(out.status, ProcedureOutcome.SUCCESS, out.error)
		self.assertEqual(out.tool_call_count, 6)
		self.assertEqual([t for t, _ in inv.calls], ["tool_a", "tool_b"] * 3)

	def test_collect_sees_each_items_own_branch_output(self):
		# REAL BUG (reported, not fixed here): _run_branch only merges node outputs whose key is NEW to the
		# parent context, so from the second foreach item on the parallel branch's fresh output is dropped and
		# collect re-reads the first item's value. Observed ['A1', 'A1', 'A1'] on both the inline and threaded path.
		for inline in (True, False):
			out = _run(self._graph(), {"rows": [1, 2, 3]}, self._invoker(), inline_parallel=inline)
			self.assertEqual(out.output, ["A1", "A2", "A3"], f"inline_parallel={inline}")

	def test_failing_branch_inside_item_fails_the_loop(self):
		inv = FakeInvoker({"tool_a": lambda a: "A"})
		out = _run(self._graph(), {"rows": [1]}, inv, inline_parallel=True)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("foreach 'loop' item 0 failed", out.error)


class TestRoutingAndValidate(unittest.TestCase):
	def test_condition_on_missing_input_key_does_not_crash_the_process(self):
		g = _graph(
			[
				{"id": "c", "type": "condition", "config": {"expression": 'input["n"] > 0', "on_true": "y", "on_false": "n"}},
				{"id": "y", "type": "output", "config": {"value": "yes"}},
				{"id": "n", "type": "output", "config": {"value": "no"}},
			],
			"c",
		)
		out = _run(g, {})
		self.assertIn(out.status, (ProcedureOutcome.FAILED, ProcedureOutcome.SUCCESS))
		if out.status == ProcedureOutcome.FAILED:
			self.assertTrue(out.error)

	def test_on_error_routes_failed_tool_to_recovery_output_and_run_succeeds(self):
		g = _graph(
			[
				{"id": "fetch", "type": "tool.call", "next": "out", "on_error": "fallback",
					"config": {"tool_id": "missing", "input": {}}},
				{"id": "out", "type": "output", "config": {"value": "primary"}},
				{"id": "fallback", "type": "output", "config": {"value": "degraded"}},
			],
			"fetch",
		)
		out = _run(g)
		self.assertEqual((out.status, out.output), (ProcedureOutcome.SUCCESS, "degraded"))
		self.assertEqual([n for n, _ in out.node_visits], ["fetch", "fallback"])

	def test_failed_tool_without_on_error_fails_run_at_that_node(self):
		g = _graph(
			[
				{"id": "fetch", "type": "tool.call", "next": "out", "config": {"tool_id": "missing", "input": {}}},
				{"id": "out", "type": "output", "config": {"value": "primary"}},
			],
			"fetch",
		)
		out = _run(g)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertEqual(out.node_id, "fetch")
		self.assertEqual(out.node_type, "tool.call")
		self.assertIn("no such tool", out.error)

	def test_validate_failure_reports_every_failed_assertion_as_json(self):
		g = _graph(
			[
				{"id": "v", "type": "validate", "next": "out", "config": {"assertions": [
					{"expression": 'input["a"] == 1', "code": "A_BAD", "message": "a must be 1"},
					{"expression": 'input["b"] == 2', "code": "B_BAD", "message": "b must be 2"},
					{"expression": 'input["c"] == 3', "code": "C_OK", "message": "unused"}]}},
				{"id": "out", "type": "output", "config": {"value": "done"}},
			],
			"v",
		)
		out = _run(g, {"a": 0, "b": 0, "c": 3})
		self.assertEqual((out.status, out.node_id, out.node_type), (ProcedureOutcome.FAILED, "v", "validate"))
		self.assertEqual([f["code"] for f in json.loads(out.error)], ["A_BAD", "B_BAD"])
		ok = _run(g, {"a": 1, "b": 2, "c": 3})
		self.assertEqual(ok.output, "done")


class TestOutputBudgetBoundary(unittest.TestCase):
	def _out(self, value, **limits):
		g = _graph([{"id": "out", "type": "output", "config": {"value": value}}], "out", **limits)
		return _run(g)

	def test_dict_exactly_at_max_bytes_passes_one_over_fails_closed(self):
		value = {"k": "x" * 20}
		size = len(json.dumps(value, default=str, ensure_ascii=False).encode("utf-8"))
		ok = self._out(value, max_output_bytes=size)
		self.assertEqual(ok.status, ProcedureOutcome.SUCCESS)
		self.assertEqual(ok.output, value)
		over = self._out(value, max_output_bytes=size - 1)
		self.assertEqual(over.status, ProcedureOutcome.FAILED)
		self.assertIn("refusing to truncate", over.error)

	def test_multibyte_counts_bytes_not_characters(self):
		value = {"k": "é" * 10}  # 20 bytes of text, 10 characters
		size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
		self.assertEqual(self._out(value, max_output_bytes=size).status, ProcedureOutcome.SUCCESS)
		self.assertEqual(self._out(value, max_output_bytes=size - 1).status, ProcedureOutcome.FAILED)

	def test_list_rows_exactly_at_limit_passes(self):
		ok = self._out(list(range(5)), max_rows=5)
		self.assertEqual(ok.status, ProcedureOutcome.SUCCESS)
		self.assertEqual(self._out(list(range(6)), max_rows=5).status, ProcedureOutcome.FAILED)

	def test_dict_field_row_count_boundary(self):
		self.assertEqual(self._out({"rows": list(range(5))}, max_rows=5).status, ProcedureOutcome.SUCCESS)
		self.assertEqual(self._out({"rows": list(range(6))}, max_rows=5).status, ProcedureOutcome.FAILED)

	def test_scalar_outputs_pass_through(self):
		for value in ("text", 3, None, True):
			self.assertEqual(self._out(value).output, value)


class _WriteFixture(unittest.TestCase):
	"""Swap ``frappe`` for a double with the cache the idempotency reservation needs (same as test_procedure_runtime)."""

	def setUp(self):
		self._prior = sys.modules.get("frappe")
		fake = types.ModuleType("frappe")
		self.cache = _FakeCache()
		fake.cache = lambda: self.cache
		fake.logger = lambda *a, **k: types.SimpleNamespace(debug=lambda *a, **k: None, warning=lambda *a, **k: None)
		sys.modules["frappe"] = fake

	def tearDown(self):
		if self._prior is not None:
			sys.modules["frappe"] = self._prior
		else:
			sys.modules.pop("frappe", None)

	@staticmethod
	def classify(tool_id):
		return types.SimpleNamespace(ptype="create" if tool_id.startswith("create") else None)

	@staticmethod
	def graph(recovery, **extra):
		cfg = {"tool_id": "create_todo", "recovery": recovery, "input": {"description": "d", "idempotency_key": "K1", "ref": {"$from": "input.ref"}}}
		cfg.update(extra)
		return _graph(
			[
				{"id": "w", "type": "tool.call", "next": "out", "config": cfg},
				{"id": "out", "type": "output", "config": {"value": {"$from": "w"}}},
			],
			"w", max_writes=3,
		)

	def run_write(self, recovery, invoker, payload=None, **extra):
		return _run(self.graph(recovery, **extra), payload or {"ref": "R-1"}, invoker, classify_tool=self.classify, procedure_name="P")


class _CountingInvoker:
	def __init__(self, table):
		self.table, self.calls = table, []

	def __call__(self, tool_id, args):
		from huf.ai.graph.procedure_runtime import ToolInvocation

		self.calls.append((tool_id, dict(args)))
		value = self.table[tool_id]
		if callable(value):
			return value(len(self.calls), args)
		return ToolInvocation(tool_id, args, success=True, result=value)


def _fail(tool_id="create_todo", error="db down"):
	from huf.ai.graph.procedure_runtime import ToolInvocation

	return lambda n, args: ToolInvocation(tool_id, args, success=False, error=error)


class TestWriteRecovery(_WriteFixture):
	def test_retry_fires_exactly_two_calls_then_fails(self):
		inv = _CountingInvoker({"create_todo": _fail()})
		out = self.run_write("retry", inv)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertEqual(len(inv.calls), 2)
		self.assertEqual(inv.calls[0], inv.calls[1])  # same idempotency_key both times
		self.assertIn("db down", out.error)

	def test_retry_recovers_when_second_attempt_succeeds(self):
		from huf.ai.graph.procedure_runtime import ToolInvocation

		inv = _CountingInvoker({"create_todo": lambda n, a: ToolInvocation("create_todo", a, success=(n > 1), result="ok", error="flaky")})
		out = self.run_write("retry", inv)
		self.assertEqual((out.status, out.output, len(inv.calls)), (ProcedureOutcome.SUCCESS, "ok", 2))

	def test_abort_and_resume_do_not_retry(self):
		for mode in ("abort", "resume"):
			inv = _CountingInvoker({"create_todo": _fail()})
			out = self.run_write(mode, inv)
			self.assertEqual(out.status, ProcedureOutcome.FAILED, mode)
			self.assertEqual(len(inv.calls), 1, mode)

	def test_invoker_exception_fails_node_not_process(self):
		def boom(n, args):
			raise RuntimeError("kaboom")

		inv = _CountingInvoker({"create_todo": boom})
		out = self.run_write("abort", inv)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("kaboom", out.error)

	def test_compensate_runs_declared_tool_with_templated_input(self):
		comp = {"tool_id": "delete_todo", "input": {"ref": {"$from": "input.ref"}, "why": "undo"}}
		inv = _CountingInvoker({"create_todo": _fail(), "delete_todo": "gone"})
		out = self.run_write("compensate", inv, on_compensate=comp)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertEqual([t for t, _ in inv.calls], ["create_todo", "delete_todo"])
		self.assertEqual(inv.calls[1][1], {"ref": "R-1", "why": "undo"})

	def test_compensate_not_run_on_success_or_without_declaration(self):
		inv = _CountingInvoker({"create_todo": "ok", "delete_todo": "gone"})
		self.run_write("compensate", inv, on_compensate={"tool_id": "delete_todo", "input": {}})
		self.assertEqual([t for t, _ in inv.calls], ["create_todo"])
		inv2 = _CountingInvoker({"create_todo": _fail()})
		out = self.run_write("compensate", inv2)
		self.assertEqual((out.status, len(inv2.calls)), (ProcedureOutcome.FAILED, 1))

	def test_compensation_failure_does_not_mask_original_error(self):
		def broken(n, args):
			raise RuntimeError("compensation broke")

		inv = _CountingInvoker({"create_todo": _fail(error="original"), "delete_todo": broken})
		out = self.run_write("compensate", inv, on_compensate={"tool_id": "delete_todo", "input": {}})
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("original", out.error)

	def test_reservation_released_after_failure_so_a_replay_can_run(self):
		inv = _CountingInvoker({"create_todo": _fail()})
		self.run_write("abort", inv)
		self.assertEqual(self.cache._store, {})

	def test_invocation_record_carries_recovery_and_keys(self):
		inv = _CountingInvoker({"create_todo": "ok"})
		out = self.run_write("abort", inv)
		rec = out.tool_invocations[0]
		self.assertEqual((rec["node_id"], rec["recovery"], rec["idempotency_key"]), ("w", "abort", "K1"))
		self.assertTrue(rec["operation_key"])

	def test_write_budget_and_external_call_cap_fail_closed(self):
		g = self.graph("abort")
		g["contract"]["limits"]["max_external_calls"] = 0
		out = _run(g, {"ref": "r"}, _CountingInvoker({"create_todo": "ok"}), classify_tool=self.classify)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("max_external_calls", out.error)


class TestNeedsConfirmation(unittest.TestCase):
	def test_unapproved_confirmation_tool_refused_and_never_invoked(self):
		g = _graph([{"id": "t", "type": "tool.call", "config": {"tool_id": "danger", "input": {}}}], "t")
		inv = FakeInvoker({"danger": "x"})
		out = _run(g, None, inv, needs_confirmation=lambda tool_id: True)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("requires confirmation", out.error)
		self.assertEqual(inv.calls, [])

	def test_approved_true_must_be_exactly_true(self):
		for value, expect in ((True, "success"), ("true", "failed"), (1, "failed"), (False, "failed")):
			g = _graph([{"id": "t", "type": "tool.call", "config": {"tool_id": "danger", "input": {}, "approved": value}}], "t")
			out = _run(g, None, FakeInvoker({"danger": "x"}), needs_confirmation=lambda tool_id: True)
			self.assertEqual(out.status, expect, repr(value))


class TestResultCacheScoping(unittest.TestCase):
	def setUp(self):
		self.store = {}
		patcher = patch.object(procedure_cache, "frappe", types.SimpleNamespace(local=types.SimpleNamespace(cache=self.store)))
		patcher.start()
		self.addCleanup(patcher.stop)

	def _put(self, **kw):
		args = dict(procedure_version="v1", inputs={"a": 1}, user="u1", company="C1", is_read_only=True, result="R")
		args.update(kw)
		procedure_cache.set_cached_result(**args)

	def _get(self, **kw):
		args = dict(procedure_version="v1", inputs={"a": 1}, user="u1", company="C1")
		args.update(kw)
		return procedure_cache.get_cached_result(**args)

	def test_hit_only_for_identical_scope(self):
		self._put()
		self.assertEqual(self._get(), "R")
		for change in ({"procedure_version": "v2"}, {"inputs": {"a": 2}}, {"user": "u2"}, {"company": "C2"}, {"company": None}):
			self.assertIsNone(self._get(**change), change)

	def test_version_is_the_fingerprint_a_new_publish_never_reuses_an_old_entry(self):
		self._put(procedure_version="fp-" + "a" * 8)
		self.assertIsNone(self._get(procedure_version="fp-" + "b" * 8))

	def test_input_key_order_and_none_vs_empty_are_normalised(self):
		self._put(inputs={"a": 1, "b": [1, 2]})
		self.assertEqual(self._get(inputs={"b": [1, 2], "a": 1}), "R")
		self._put(inputs=None, result="EMPTY")
		self.assertEqual(self._get(inputs={}), "EMPTY")

	def test_nested_list_order_is_significant(self):
		self._put(inputs={"b": [1, 2]})
		self.assertIsNone(self._get(inputs={"b": [2, 1]}))

	def test_write_procedure_is_never_cached(self):
		for flag in (False, None, 0):
			with self.assertRaises(procedure_cache.MutatingProcedureCacheError):
				self._put(is_read_only=flag)
		self.assertEqual(self.store, {})

	def test_missing_version_or_user_is_rejected(self):
		with self.assertRaises(ValueError):
			self._get(procedure_version="")
		with self.assertRaises(ValueError):
			self._get(user="")

	def test_bust_removes_only_that_entry(self):
		self._put()
		self._put(user="u2", result="R2")
		procedure_cache.bust_procedure_cache(procedure_version="v1", inputs={"a": 1}, user="u1", company="C1")
		self.assertIsNone(self._get())
		self.assertEqual(self._get(user="u2"), "R2")

	def test_a_fresh_request_dict_sees_nothing(self):
		self._put()
		self.store.clear()
		self.assertIsNone(self._get())


class TestCacheHitStamp(unittest.TestCase):
	class _Run:
		def __init__(self):
			self.started_at = None
			self.steps = []

		def append(self, table, row):
			assert table == "steps"
			obj = types.SimpleNamespace()
			self.steps.append(obj)
			return obj

	def test_stamp_marks_completed_with_one_step_row_and_marker(self):
		from huf.ai.graph.procedure_runtime import stamp_cache_hit

		run = self._Run()
		stamp_cache_hit(run, "2026-01-01 00:00:00")
		self.assertEqual(run.status, "Completed")
		self.assertEqual(json.loads(run.intermediate_outputs), {"__cache_hit__": True})
		self.assertEqual(len(run.steps), 1)
		step = run.steps[0]
		self.assertEqual((step.node_id, step.node_type, step.status, step.attempt), ("__cache_hit__", "cache_hit", "Completed", 1))
		self.assertEqual(run.started_at, "2026-01-01 00:00:00")

	def test_stamp_keeps_an_earlier_start_and_tolerates_a_run_without_append(self):
		from huf.ai.graph.procedure_runtime import stamp_cache_hit

		run = types.SimpleNamespace(started_at="earlier")
		stamp_cache_hit(run, "now")
		self.assertEqual((run.started_at, run.completed_at, run.status), ("earlier", "now", "Completed"))
