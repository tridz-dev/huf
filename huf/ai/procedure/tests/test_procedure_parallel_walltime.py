# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T0 proof of how a Procedure ``parallel`` node really executes, with no sleeps that decide the outcome.

Evidence this file replaces: FINAL.md and round13/LIVE6 state that the production path (``inline_parallel=True``)
runs branches one after another so wall time is the SUM of the branches, and that ``max_concurrency`` has no
timing effect on a Procedure parallel node. Neither was ever measured. Here a fake invoker advances a fake clock
and tracks in-flight calls instead.

* inline (production): max in-flight == 1, strict branch order, clock total == sum of branch costs, and
  ``max_concurrency`` 1/3/10 give byte-identical results.
* threaded (default of ``execute_procedure``): a Barrier only opens when every branch is in flight at once, so a
  pass proves overlap; ``max_concurrency`` bounds in-flight calls (checked as an upper bound, never as timing).

Run with:
  python -m pytest huf/ai/procedure/tests/test_procedure_parallel_walltime.py
"""

from __future__ import annotations

import random
import threading
import unittest

from huf.ai.graph.executor import PinnedVersion
from huf.ai.graph.procedure_runtime import ProcedureOutcome, ToolInvocation, execute_procedure

SEED = 1337


def _contract(**limits):
	base = dict(
		max_nodes=50, max_rows=1000, max_output_bytes=1_000_000, max_parallel_calls=8,
		max_foreach_iterations=100, max_external_calls=50, max_writes=0, max_wall_time_ms=30_000,
		fail_closed=True,
	)
	base.update(limits)
	return {
		"input_schema": {}, "output_schema": {}, "applies_when": [],
		"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
		"limits": base,
	}


def _graph(branch_ids, *, order=None, **parallel_cfg):
	ids = list(order or branch_ids)
	cfg = {"branches": [[b] for b in ids], "join": "all"}
	cfg.update(parallel_cfg)
	nodes = [{"id": "fan", "type": "parallel", "config": cfg, "next": "out"}]
	nodes += [{"id": b, "type": "tool.call", "config": {"tool_id": f"t_{b}", "input": {}}} for b in branch_ids]
	nodes.append({"id": "out", "type": "output", "config": {"value": {b: {"$from": b} for b in sorted(branch_ids)}}})
	return {"schema_version": "1.0.0", "profile": "procedure", "entry": "fan", "contract": _contract(), "nodes": nodes}


def _pin(graph):
	return PinnedVersion.pin(graph)


class FakeClockInvoker:
	"""Thread-safe invoker: charges a fixed cost per call to a fake clock and tracks overlap."""

	def __init__(self, costs, *, barrier=None, hold_s=0.0, fail=()):
		self.costs = costs
		self.barrier = barrier
		self.hold_s = hold_s
		self.fail = set(fail)
		self.lock = threading.Lock()
		self.now = 0.0
		self.in_flight = 0
		self.max_in_flight = 0
		self.log = []  # (tool_id, start, end) on the fake clock

	def __call__(self, tool_id, args):
		with self.lock:
			self.in_flight += 1
			self.max_in_flight = max(self.max_in_flight, self.in_flight)
			start = self.now
		try:
			if self.barrier is not None:
				self.barrier.wait(timeout=5)
			if self.hold_s:
				threading.Event().wait(self.hold_s)
		finally:
			with self.lock:
				self.in_flight -= 1
				self.now += self.costs.get(tool_id, 1.0)
				self.log.append((tool_id, start, self.now))
		if tool_id in self.fail:
			return ToolInvocation(tool_id, args, success=False, error=f"{tool_id} exploded")
		return ToolInvocation(tool_id, args, success=True, result=f"r_{tool_id}")


def _costs(ids):
	rng = random.Random(SEED)
	return {f"t_{i}": float(rng.randint(1, 9)) for i in ids}


IDS = ["a", "b", "c", "d"]


class TestInlineIsSequential(unittest.TestCase):
	def _run(self, graph, invoker):
		return execute_procedure(_pin(graph), {}, tool_invoker=invoker, inline_parallel=True)

	def test_never_overlaps_and_wall_is_the_sum(self):
		costs = _costs(IDS)
		inv = FakeClockInvoker(costs)
		out = self._run(_graph(IDS), inv)
		self.assertEqual(out.status, ProcedureOutcome.SUCCESS)
		self.assertEqual(inv.max_in_flight, 1)
		self.assertEqual(inv.now, sum(costs.values()))
		spans = [(s, e) for _, s, e in inv.log]
		self.assertTrue(all(prev_end <= nxt_start for (_, prev_end), (nxt_start, _) in zip(spans, spans[1:])))

	def test_runs_in_declaration_order(self):
		order = ["c", "a", "d", "b"]
		inv = FakeClockInvoker(_costs(IDS))
		self._run(_graph(IDS, order=order), inv)
		self.assertEqual([t for t, *_ in inv.log], [f"t_{b}" for b in order])

	def test_max_concurrency_has_no_effect(self):
		results = []
		for conc in (None, 1, 3, 10, 100):
			cfg = {} if conc is None else {"max_concurrency": conc}
			inv = FakeClockInvoker(_costs(IDS))
			out = self._run(_graph(IDS, **cfg), inv)
			results.append((out.status, out.output, [t for t, *_ in inv.log], inv.now, inv.max_in_flight))
		self.assertEqual(len({repr(r) for r in results}), 1, results)
		self.assertEqual(results[0][4], 1)

	def test_output_independent_of_branch_order(self):
		outs = []
		for order in (IDS, list(reversed(IDS)), ["b", "d", "a", "c"]):
			outs.append(self._run(_graph(IDS, order=order), FakeClockInvoker(_costs(IDS))).output)
		self.assertTrue(all(o == outs[0] for o in outs))
		self.assertEqual(outs[0], {b: f"r_t_{b}" for b in IDS})

	def test_failure_still_runs_every_branch_characterisation(self):
		# Inline mode has no fail-fast: branches after the failing one still run (and would still write).
		inv = FakeClockInvoker(_costs(IDS), fail={"t_b"})
		out = self._run(_graph(IDS), inv)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("branch 1", out.error)
		self.assertIn("exploded", out.error)
		self.assertEqual([t for t, *_ in inv.log], [f"t_{b}" for b in IDS])

	def test_join_any_and_first_n_still_execute_every_branch(self):
		for cfg in ({"join": "any"}, {"join": "first_n", "first_n": 2}):
			inv = FakeClockInvoker(_costs(IDS))
			out = self._run(_graph(IDS, **cfg), inv)
			self.assertEqual(out.status, ProcedureOutcome.SUCCESS, cfg)
			self.assertEqual(len(inv.log), len(IDS), cfg)

	def test_on_branch_error_continue_tolerates_failure(self):
		inv = FakeClockInvoker(_costs(IDS), fail={"t_c"})
		out = self._run(_graph(IDS, on_branch_error="continue"), inv)
		self.assertEqual(out.status, ProcedureOutcome.SUCCESS)
		self.assertEqual(len(inv.log), len(IDS))

	def test_join_any_fails_when_every_branch_fails(self):
		inv = FakeClockInvoker(_costs(IDS), fail={f"t_{b}" for b in IDS})
		out = self._run(_graph(IDS, join="any", on_branch_error="continue"), inv)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)

	def test_over_max_parallel_calls_rejected_before_any_branch(self):
		inv = FakeClockInvoker(_costs(IDS))
		out = self._run(_graph(IDS, max_parallel_calls=3), inv)
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
		self.assertIn("max_parallel_calls", out.error)
		self.assertEqual(inv.log, [])


class TestThreadedPathOverlaps(unittest.TestCase):
	def _run(self, graph, invoker):
		return execute_procedure(_pin(graph), {}, tool_invoker=invoker)

	def test_all_branches_in_flight_together(self):
		inv = FakeClockInvoker(_costs(IDS), barrier=threading.Barrier(len(IDS)))
		out = self._run(_graph(IDS), inv)
		self.assertEqual(out.status, ProcedureOutcome.SUCCESS, out.error)
		self.assertEqual(inv.max_in_flight, len(IDS))

	def test_max_concurrency_bounds_in_flight(self):
		for conc in (1, 2, 3):
			inv = FakeClockInvoker(_costs(IDS), hold_s=0.01)
			out = self._run(_graph(IDS, max_concurrency=conc), inv)
			self.assertEqual(out.status, ProcedureOutcome.SUCCESS, conc)
			self.assertLessEqual(inv.max_in_flight, conc, conc)

	def test_threaded_and_inline_agree_on_results(self):
		inline = execute_procedure(_pin(_graph(IDS)), {}, tool_invoker=FakeClockInvoker(_costs(IDS)), inline_parallel=True)
		threaded = self._run(_graph(IDS), FakeClockInvoker(_costs(IDS), hold_s=0.005))
		self.assertEqual(inline.output, threaded.output)
		self.assertEqual(inline.node_visits, threaded.node_visits)

	def test_threaded_fail_closed_on_one_failing_branch(self):
		out = self._run(_graph(IDS), FakeClockInvoker(_costs(IDS), fail={"t_d"}))
		self.assertEqual(out.status, ProcedureOutcome.FAILED)
