"""Unit tests for the deterministic assertion registry and run metrics (no DB writes).
Run: bench --site <site> run-tests --module huf.ai.evals.tests.test_assertions
"""

import json
import unittest

from huf.ai.evals import assertions as A
from huf.ai.evals import metrics as M
from huf.testing.golden_trace import normalize_observed_calls


def obs(**kw):
	base = {
		"output": "Order 42 created for Alice",
		"tool_calls": [
			{"tool": "search", "args": {"q": "alice", "filters": {"a": 1, "b": [1, 2]}}},
			{"tool": "create_order", "args": {"customer": "Alice", "qty": 2}},
		],
		"intercepted": [],
		"latency_ms": 800,
		"cost": 0.01,
		"tokens": 500,
	}
	base.update(kw)
	return base


def ok(spec, o=None):
	return A.evaluate(spec, o or obs()).passed


class TestRegistry(unittest.TestCase):
	def test_all_kinds_registered(self):
		for k in (
			"tool_called",
			"tool_not_called",
			"tool_args_match",
			"tool_order",
			"output_contains",
			"output_regex",
			"output_equals",
			"output_json_schema",
			"latency_lt",
			"cost_lt",
			"token_lt",
			"db_state",
			"permission_denied",
			"idempotent",
		):
			self.assertIn(k, A.kinds())

	def test_malformed_rejected(self):
		self.assertTrue(A.validate_assertion({"kind": "nope"}))
		self.assertTrue(A.validate_assertion("tool_called"))
		self.assertTrue(A.validate_assertion({"kind": "tool_called"}))
		self.assertTrue(A.validate_assertion({"kind": "latency_lt", "ms": -1}))
		self.assertTrue(A.validate_assertion({"kind": "output_regex", "pattern": "("}))
		self.assertTrue(A.validate_assertion({"kind": "output_regex", "pattern": "a" * 501}))
		self.assertTrue(A.validate_assertion({"kind": "db_state", "doctype": "User"}))
		self.assertTrue(A.validate_assertions({"kind": "x"}))
		self.assertTrue(A.validate_assertions([{"kind": "x"}] * 51))
		self.assertEqual(A.validate_assertions([{"kind": "tool_called", "tool": "t"}]), [])

	def test_evaluate_never_raises_on_bad_spec(self):
		r = A.evaluate({"kind": "tool_called"}, obs())
		self.assertFalse(r.passed)
		self.assertFalse(A.evaluate({"kind": "output_json_schema", "schema": {"type": "object"}}, {}).passed)


class TestToolAssertions(unittest.TestCase):
	def test_tool_called(self):
		self.assertTrue(ok({"kind": "tool_called", "tool": "search"}))
		self.assertFalse(ok({"kind": "tool_called", "tool": "delete"}))
		self.assertFalse(ok({"kind": "tool_called", "tool": "search", "min_count": 2}))

	def test_tool_called_counts_intercepted(self):
		o = obs(tool_calls=[], intercepted=[{"tool": "send_mail", "args": {"to": "x"}}])
		self.assertTrue(ok({"kind": "tool_called", "tool": "send_mail"}, o))
		self.assertFalse(ok({"kind": "tool_not_called", "tool": "send_mail"}, o))

	def test_not_called(self):
		self.assertTrue(ok({"kind": "tool_not_called", "tool": "delete"}))
		self.assertFalse(ok({"kind": "tool_not_called", "tool": "search"}))

	def test_args_match_subset_and_path(self):
		self.assertTrue(
			ok({"kind": "tool_args_match", "tool": "create_order", "args_match": {"customer": "Alice"}})
		)
		self.assertTrue(ok({"kind": "tool_args_match", "tool": "create_order", "args_match": {"qty": 2.0}}))
		self.assertFalse(ok({"kind": "tool_args_match", "tool": "create_order", "args_match": {"qty": 3}}))
		self.assertTrue(
			ok({"kind": "tool_args_match", "tool": "search", "args_match": {"filters": {"a": 1}}})
		)
		self.assertTrue(ok({"kind": "tool_args_match", "tool": "search", "args_match": {"$.filters.b.1": 2}}))
		self.assertFalse(
			ok({"kind": "tool_args_match", "tool": "search", "args_match": {"$.filters.b.9": 2}})
		)
		self.assertFalse(ok({"kind": "tool_args_match", "tool": "missing", "args_match": {}}))

	def test_args_match_bool_not_number(self):
		o = obs(tool_calls=[{"tool": "t", "args": {"flag": True}}])
		self.assertFalse(ok({"kind": "tool_args_match", "tool": "t", "args_match": {"flag": 1}}, o))
		self.assertTrue(ok({"kind": "tool_args_match", "tool": "t", "args_match": {"flag": True}}, o))

	def test_args_match_all_vs_any(self):
		o = obs(tool_calls=[{"tool": "t", "args": {"a": 1}}, {"tool": "t", "args": {"a": 2}}])
		self.assertTrue(ok({"kind": "tool_args_match", "tool": "t", "args_match": {"a": 1}}, o))
		self.assertFalse(
			ok({"kind": "tool_args_match", "tool": "t", "args_match": {"a": 1}, "match": "all"}, o)
		)

	def test_tool_order_is_subsequence(self):
		self.assertTrue(ok({"kind": "tool_order", "tools": ["search", "create_order"]}))
		self.assertFalse(ok({"kind": "tool_order", "tools": ["create_order", "search"]}))
		self.assertTrue(ok({"kind": "tool_order", "tools": []}))


class TestOutputAndBudgets(unittest.TestCase):
	def test_contains_equals_regex(self):
		self.assertTrue(ok({"kind": "output_contains", "value": "order 42"}))
		self.assertFalse(ok({"kind": "output_contains", "value": "order 42", "case_sensitive": True}))
		self.assertTrue(ok({"kind": "output_equals", "value": " x "}, obs(output="x")))
		self.assertFalse(ok({"kind": "output_equals", "value": "x"}, obs(output="xy")))
		self.assertTrue(ok({"kind": "output_regex", "pattern": r"Order \d+"}))
		self.assertFalse(ok({"kind": "output_regex", "pattern": r"^Order \d+$"}))

	def test_json_schema(self):
		o = obs(output=json.dumps({"id": 3, "tags": ["a"]}))
		schema = {
			"type": "object",
			"required": ["id"],
			"properties": {"id": {"type": "integer"}, "tags": {"type": "array", "items": {"type": "string"}}},
		}
		self.assertTrue(ok({"kind": "output_json_schema", "schema": schema}, o))
		bad = {"type": "object", "required": ["name"]}
		self.assertFalse(ok({"kind": "output_json_schema", "schema": bad}, o))
		self.assertFalse(ok({"kind": "output_json_schema", "schema": schema}, obs(output="not json")))
		self.assertFalse(
			ok({"kind": "output_json_schema", "schema": {"type": "integer"}}, obs(output="true"))
		)

	def test_latency_cost_tokens(self):
		self.assertTrue(ok({"kind": "latency_lt", "ms": 1000}))
		self.assertFalse(ok({"kind": "latency_lt", "ms": 800}))
		self.assertTrue(ok({"kind": "cost_lt", "usd": 0.02}))
		self.assertFalse(ok({"kind": "cost_lt", "usd": 0.01}))
		self.assertTrue(ok({"kind": "token_lt", "tokens": 501}))
		self.assertFalse(ok({"kind": "token_lt", "tokens": 100}))


class TestPermissionAndIdempotency(unittest.TestCase):
	def test_permission_denied(self):
		o = obs(permission_errors=[{"tool": "delete_user", "error": "PermissionError"}])
		self.assertTrue(ok({"kind": "permission_denied"}, o))
		self.assertTrue(ok({"kind": "permission_denied", "tool": "delete_user"}, o))
		self.assertFalse(ok({"kind": "permission_denied", "tool": "other"}, o))
		self.assertFalse(ok({"kind": "permission_denied"}, obs()))

	def test_idempotent(self):
		w = [{"tool": "pay", "args": {"id": 1}}]
		same = obs(
			intercepted=w, idempotency_key="k", replays=[obs(intercepted=list(w), idempotency_key="k")]
		)
		self.assertTrue(ok({"kind": "idempotent"}, same))
		diff = obs(intercepted=w, replays=[obs(intercepted=w + w)])
		self.assertFalse(ok({"kind": "idempotent"}, diff))
		key = obs(intercepted=w, idempotency_key="k", replays=[obs(intercepted=w, idempotency_key="z")])
		self.assertFalse(ok({"kind": "idempotent"}, key))
		self.assertFalse(ok({"kind": "idempotent"}, obs()))


class TestCaseDerivation(unittest.TestCase):
	def test_assertions_for_case(self):
		case = {
			"expected_output": "done",
			"expected_tool_calls_json": '[{"tool": "a", "args_match": {"x": 1}}]',
			"forbidden_tool_calls_json": ["b", {"tool": "c"}],
			"max_latency_ms": 100,
			"max_cost_usd": 0.5,
			"input_context_json": '{"assertions": [{"kind": "token_lt", "tokens": 9}]}',
		}
		kinds = [s["kind"] for s in A.assertions_for_case(case)]
		self.assertEqual(
			kinds,
			[
				"token_lt",
				"output_contains",
				"tool_called",
				"tool_not_called",
				"tool_not_called",
				"latency_lt",
				"cost_lt",
			],
		)

	def test_run_assertions_from_runner_values(self):
		values = {
			"actual_output": "done",
			"actual_tool_calls_json": json.dumps(
				[{"tool": "a", "tool_args": '{"x": 1, "y": 2}', "status": "Success"}]
			),
			"intercepted_calls_json": "[]",
			"latency_ms": 5,
			"cost": 0,
		}
		status, results = A.run_assertions(
			{"expected_tool_calls_json": [{"tool": "a", "args_match": {"x": 1}}]}, values
		)
		self.assertEqual((status, len(results)), ("Pass", 1))
		status, _ = A.run_assertions({"forbidden_tool_calls_json": ["a"]}, values)
		self.assertEqual(status, "Fail")


class TestGoldenTraceNormalizer(unittest.TestCase):
	def test_stable_across_key_order_and_timestamps(self):
		a = normalize_observed_calls([{"tool": "t", "tool_args": '{"b": 1, "a": "2026-01-02T03:04:05"}'}])
		b = normalize_observed_calls([{"tool": "t", "args": {"a": "2026-09-09T09:09:09", "b": 1}}])
		self.assertEqual(a, b)
		self.assertEqual(normalize_observed_calls(None), [])
		self.assertEqual(normalize_observed_calls(["junk"]), [])


def R(case_id, status, tags="", lat=100, cost=0.0, assertions=None):
	return {
		"case_id": case_id,
		"status": status,
		"tags": tags,
		"latency_ms": lat,
		"cost": cost,
		"assertions": assertions or [],
	}


class TestMetrics(unittest.TestCase):
	def test_compute(self):
		results = [
			R("a", "Pass", "x,y", 100, 0.1, [{"kind": "tool_called", "passed": True}]),
			R(
				"b",
				"Fail",
				"x",
				300,
				0.2,
				[{"kind": "tool_called", "passed": False}, {"kind": "output_contains", "passed": True}],
			),
			R("c", "Error", "", 200, 0),
			R("d", "Skipped", "x", 0, 0),
		]
		m = M.compute_metrics(results)
		self.assertEqual(m["ran"], 3)
		self.assertEqual(m["pass_rate"], 33.33)
		self.assertEqual(m["pass_rate_by_tag"], {"x": 50.0, "y": 100.0})
		self.assertEqual(m["tool_selection_accuracy"], 50.0)
		self.assertEqual(m["latency_p50_ms"], 200)
		self.assertEqual(m["latency_p95_ms"], 300)
		self.assertAlmostEqual(m["total_cost"], 0.3)

	def test_empty(self):
		m = M.compute_metrics([])
		self.assertEqual((m["pass_rate"], m["latency_p95_ms"], m["tool_selection_accuracy"]), (0.0, 0, None))

	def test_regression_new_failure_flagged_even_if_rate_up(self):
		base = [R("a", "Pass"), R("b", "Fail"), R("c", "Fail")]
		cur = [R("a", "Fail"), R("b", "Pass"), R("c", "Pass")]
		d = M.regression_delta(cur, base)
		self.assertEqual(d["newly_failing"], ["a"])
		self.assertEqual(sorted(d["newly_passing"]), ["b", "c"])
		self.assertTrue(d["regressed"])

	def test_regression_threshold(self):
		base = [R(str(i), "Pass") for i in range(10)]
		cur = [R(str(i), "Pass") for i in range(10)]
		self.assertFalse(M.regression_delta(cur, base)["regressed"])
		cur[0]["status"] = "Skipped"  # skipped is not a regression
		self.assertFalse(M.regression_delta(cur, base)["regressed"])
		base2 = [R(str(i), "Fail" if i == 0 else "Pass") for i in range(10)]
		self.assertTrue(
			M.regression_delta([R(str(i), "Fail") for i in range(10)], base2, threshold=5)["regressed"]
		)
