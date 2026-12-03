# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Unit tests for shared parallel join policies, the scheduler and publish-time parallel checks (T05-PR1).

Frappe-free. Run with:
  bench --site <site> run-tests --app huf --module huf.ai.graph.tests.test_parallel_policy
"""

import threading
import time
import unittest

from huf.ai.graph.parallel.helpers import (
	ParallelPolicy,
	effective_workers,
	evaluate_join,
	join_satisfied,
	policy_from_config,
	should_stop,
)
from huf.ai.graph.scheduler import BranchResult, ParallelLimitExceeded, run_parallel_branches
from huf.ai.graph.tests.test_graph_validator import _contract, _graph, _node, _validate
from huf.ai.graph.validation.parallel_checks import check_parallel_nodes


def _ok(i, delay=0.0):
	def fn():
		time.sleep(delay)
		return BranchResult(index=i, ok=True)

	return fn


def _bad(i, delay=0.0):
	def fn():
		time.sleep(delay)
		return BranchResult(index=i, ok=False, error="boom")

	return fn


class TestPolicyHelpers(unittest.TestCase):
	def test_defaults_are_legacy(self):
		p = policy_from_config({"join": "all", "branches": [["a"]]})
		self.assertTrue(p.is_default)
		self.assertTrue(policy_from_config(None).is_default)

	def test_should_stop_and_join(self):
		fail = ParallelPolicy()
		self.assertTrue(should_stop(fail, 3, 0, 1))
		self.assertFalse(should_stop(fail, 3, 2, 0))
		self.assertTrue(join_satisfied(fail, 3, 3, 0))
		any_ = ParallelPolicy(join="any", on_branch_error="continue")
		self.assertTrue(should_stop(any_, 3, 1, 0))
		self.assertFalse(should_stop(any_, 3, 0, 2))
		self.assertTrue(should_stop(any_, 3, 0, 3))  # quorum unreachable
		cont_all = ParallelPolicy(on_branch_error="continue")
		self.assertFalse(should_stop(cont_all, 3, 1, 2))
		self.assertTrue(join_satisfied(cont_all, 3, 1, 2))

	def test_effective_workers(self):
		self.assertEqual(effective_workers(5, None), 5)
		self.assertEqual(effective_workers(5, 2), 2)
		self.assertEqual(effective_workers(2, 9), 2)

	def test_evaluate_join_reports_lowest_failure(self):
		results = [
			BranchResult(0, True),
			BranchResult(1, False, error="x"),
			BranchResult(2, False, error="y"),
		]
		verdict = evaluate_join(results, ParallelPolicy())
		self.assertFalse(verdict.ok)
		self.assertEqual(verdict.failure.index, 1)


class TestScheduler(unittest.TestCase):
	def test_default_order_and_results(self):
		res = run_parallel_branches([_ok(0, 0.05), _ok(1), _ok(2, 0.02)], max_parallel_calls=4)
		self.assertEqual([r.index for r in res], [0, 1, 2])
		self.assertTrue(all(r.ok for r in res))

	def test_default_fail_closed_unchanged(self):
		res = run_parallel_branches([_ok(0, 0.05), _bad(1)], max_parallel_calls=4)
		self.assertTrue(res[0].ok or res[0].error)  # branch 0 either finished or was never read
		self.assertFalse(res[1].ok)
		self.assertFalse(res[1].skipped)

	def test_limit_exceeded(self):
		with self.assertRaises(ParallelLimitExceeded):
			run_parallel_branches([_ok(0), _ok(1)], max_parallel_calls=1)

	def test_join_any_skips_rest(self):
		res = run_parallel_branches(
			[_ok(0, 0.3), _ok(1), _ok(2, 0.3)],
			max_parallel_calls=4,
			policy=ParallelPolicy(join="any"),
		)
		self.assertTrue(res[1].ok)
		self.assertTrue(evaluate_join(res, ParallelPolicy(join="any")).ok)

	def test_first_n(self):
		policy = ParallelPolicy(join="first_n", first_n=2, max_concurrency=1)
		res = run_parallel_branches([_ok(0), _ok(1), _ok(2), _ok(3)], max_parallel_calls=4, policy=policy)
		self.assertTrue(res[0].ok and res[1].ok)
		self.assertTrue(res[2].skipped and res[3].skipped)
		self.assertTrue(evaluate_join(res, policy).ok)

	def test_continue_tolerates_failure(self):
		policy = ParallelPolicy(on_branch_error="continue")
		res = run_parallel_branches([_bad(0), _ok(1, 0.05), _ok(2)], max_parallel_calls=4, policy=policy)
		self.assertEqual([r.ok for r in res], [False, True, True])
		self.assertTrue(evaluate_join(res, policy).ok)

	def test_any_with_continue_all_fail(self):
		policy = ParallelPolicy(join="any", on_branch_error="continue")
		res = run_parallel_branches([_bad(0), _bad(1)], max_parallel_calls=4, policy=policy)
		verdict = evaluate_join(res, policy)
		self.assertFalse(verdict.ok)
		self.assertIsNotNone(verdict.failure)

	def test_max_concurrency_bound(self):
		live = 0
		peak = 0
		lock = threading.Lock()

		def make(i):
			def fn():
				nonlocal live, peak
				with lock:
					live += 1
					peak = max(peak, live)
				time.sleep(0.03)
				with lock:
					live -= 1
				return BranchResult(index=i, ok=True)

			return fn

		res = run_parallel_branches(
			[make(i) for i in range(6)], max_parallel_calls=8, policy=ParallelPolicy(max_concurrency=2)
		)
		self.assertTrue(all(r.ok for r in res))
		self.assertLessEqual(peak, 2)

	def test_worker_exception_fails_branch(self):
		def crash():
			raise RuntimeError("kaput")

		res = run_parallel_branches([crash], max_parallel_calls=2)
		self.assertFalse(res[0].ok)
		self.assertIn("kaput", res[0].error)


def _p(config, nid="p"):
	return {"id": nid, "type": "parallel", "config": config}


class TestParallelChecks(unittest.TestCase):
	def codes(self, nodes):
		return [e.code for e in check_parallel_nodes(nodes)]

	def test_valid(self):
		nodes = [_p({"branches": [["a"], ["b"]], "join": "first_n", "first_n": 2, "max_concurrency": 2})]
		self.assertEqual(self.codes(nodes), [])

	def test_missing_join(self):
		self.assertIn("PARALLEL_MISSING_JOIN", self.codes([_p({"branches": [["a"]]})]))

	def test_first_n_rules(self):
		self.assertIn("PARALLEL_BAD_FIRST_N", self.codes([_p({"branches": [["a"]], "join": "first_n"})]))
		self.assertIn(
			"PARALLEL_BAD_FIRST_N", self.codes([_p({"branches": [["a"]], "join": "first_n", "first_n": 3})])
		)
		self.assertIn(
			"PARALLEL_BAD_FIRST_N", self.codes([_p({"branches": [["a"]], "join": "all", "first_n": 1})])
		)

	def test_bad_enums_and_concurrency(self):
		cfg = {"branches": [["a"]], "join": "some", "on_branch_error": "ignore", "max_concurrency": 0}
		codes = self.codes([_p(cfg)])
		self.assertIn("PARALLEL_BAD_JOIN", codes)
		self.assertIn("PARALLEL_BAD_ON_ERROR", codes)
		self.assertIn("PARALLEL_BAD_CONCURRENCY", codes)

	def test_shared_node(self):
		self.assertIn("PARALLEL_SHARED_NODE", self.codes([_p({"branches": [["a"], ["a"]], "join": "all"})]))

	def test_shared_write(self):
		nodes = [
			_p({"branches": [["a"], ["b"]], "join": "all"}),
			{"id": "a", "type": "transform", "config": {"variable": "total"}},
			{"id": "b", "type": "transform", "config": {"variable": "total"}},
		]
		self.assertIn("PARALLEL_SHARED_WRITE", self.codes(nodes))
		nodes[2]["config"]["variable"] = "other"
		self.assertNotIn("PARALLEL_SHARED_WRITE", self.codes(nodes))

	def test_nesting_depth(self):
		def nest(n):
			nodes = []
			for i in range(n):
				branch = [f"p{i + 1}"] if i + 1 < n else ["leaf"]
				nodes.append(_p({"branches": [branch], "join": "all"}, f"p{i}"))
			return nodes

		self.assertEqual(self.codes(nest(2)), [])
		self.assertIn("PARALLEL_TOO_DEEP", self.codes(nest(3)))

	def test_cyclic_nesting_terminates(self):
		nodes = [_p({"branches": [["q"]], "join": "all"}, "p"), _p({"branches": [["p"]], "join": "all"}, "q")]
		self.codes(nodes)  # must not recurse forever


class TestValidatorIntegration(unittest.TestCase):
	def _graph(self, cfg):
		nodes = [
			_node("p", "parallel", cfg, next_="out"),
			_node("a", "transform", {"op": "pick", "input": {"ref": "input"}, "fields": ["x"]}),
			_node("b", "transform", {"op": "pick", "input": {"ref": "input"}, "fields": ["x"]}),
			_node("out", "output", {"value": {"literal": 1}}),
		]
		return _graph(nodes, "p", contract=_contract())

	def test_schema_accepts_new_fields(self):
		cfg = {"branches": [["a"], ["b"]], "join": "any", "max_concurrency": 2, "on_branch_error": "continue"}
		result = _validate(self._graph(cfg))
		self.assertNotIn("SCHEMA", [e.code for e in result.errors if "join" in str(e.field)])

	def test_schema_rejects_unknown_join(self):
		result = _validate(self._graph({"branches": [["a"]], "join": "race"}))
		self.assertFalse(result.ok)

	def test_publish_rejects_first_n_over_branches(self):
		cfg = {"branches": [["a"], ["b"]], "join": "first_n", "first_n": 5}
		codes = [e.code for e in _validate(self._graph(cfg)).errors]
		self.assertTrue("PARALLEL_BAD_FIRST_N" in codes or "SCHEMA" in codes)


if __name__ == "__main__":
	unittest.main()
