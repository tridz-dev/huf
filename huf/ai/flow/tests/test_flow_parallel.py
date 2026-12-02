# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""T05-PR2: Flow ``parallel`` node and ``foreach`` ``mode: parallel``.

Unit tests (no database use): the thread allow-list, context isolation, the scheduler glue (ordering, join policies,
partial failure, cancel, the "no DB from a worker thread" rule) and the validator wiring.
Bench tests (``TestFlowParallelBench``): a real flow run through the real engine.

Run with:
    bench --site <site> run-tests --app huf --module huf.ai.flow.tests.test_flow_parallel
"""

import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow import engine as flow_engine
from huf.ai.flow.parallel import context as pctx
from huf.ai.flow.parallel import executor as pexec
from huf.ai.flow.parallel import safety
from huf.ai.graph.executor import GraphContext, Outcome, PinnedVersion
from huf.ai.graph.validator import FLOW_NODE_TYPES, get_flow_node_types, validate_graph

LIMITS = {
	"max_nodes": 100,
	"max_rows": 1000,
	"max_output_bytes": 100_000,
	"max_parallel_calls": 8,
	"max_foreach_iterations": 100,
	"max_external_calls": 5,
	"max_writes": 0,
	"max_wall_time_ms": 5000,
	"fail_closed": True,
}
CONTRACT = {
	"input_schema": {"type": "object"},
	"output_schema": {"type": "object"},
	"applies_when": [],
	"permission_envelope": {"read": [], "write": [], "http": "none", "code": "none"},
	"limits": LIMITS,
}


def _t(node_id, value, nxt=None):
	node = {"id": node_id, "type": "transform", "config": {"op": "coalesce", "input": {"values": [value]}}}
	if nxt:
		node["next"] = nxt
	return node


def _run():
	return SimpleNamespace(name="FR-T05PR2", status="Running", run_mode="")


def _ctx(data=None):
	return GraphContext(data or {})


def _ok(output):
	return {"status": "success", "result": output, "output": output}


# ---------------------------------------------------------------------------
# safety (pure)
# ---------------------------------------------------------------------------


class TestSafety(unittest.TestCase):
	def test_only_context_reading_steps_are_thread_safe(self):
		for ntype in ("transform", "validate"):
			self.assertIsNone(safety.unsafe_reason({"id": "x", "type": ntype, "config": {}}))
		self.assertIsNone(
			safety.unsafe_reason({"id": "x", "type": "condition", "config": {"expression": "1 == 1"}})
		)

	def test_db_touching_steps_are_refused_with_a_readable_reason(self):
		for ntype in (
			"agent.run",
			"tool.call",
			"doc.get",
			"doc.update",
			"doc.create",
			"knowledge.search",
			"send.message",
			"flow.call",
			"code.run",
			"state.set",
			"wait",
			"human.approval",
			"llm.extract",
			"parallel",
		):
			reason = safety.unsafe_reason({"id": "x", "type": ntype, "config": {}})
			self.assertIn("cannot run inside a parallel branch", reason, ntype)

	def test_missing_step_and_retry_are_refused(self):
		self.assertIn("no longer exists", safety.unsafe_reason(None))
		self.assertIn(
			"try again",
			safety.unsafe_reason({"id": "x", "type": "transform", "config": {"retry": {"attempts": 3}}}),
		)

	def test_condition_reading_facts_is_refused(self):
		with patch("huf.ai.flow.support.facts.names_used", return_value=["customer_tier"]):
			reason = safety.unsafe_reason(
				{"id": "c", "type": "condition", "config": {"expression": "facts['x']"}}
			)
		self.assertIn("app facts", reason)

	def test_clamp_concurrency(self):
		self.assertEqual(safety.clamp_concurrency(None), 4)
		self.assertEqual(safety.clamp_concurrency(0), 4)
		self.assertEqual(safety.clamp_concurrency(True), 4)
		self.assertEqual(safety.clamp_concurrency("3"), 4)
		self.assertEqual(safety.clamp_concurrency(3), 3)
		self.assertEqual(safety.clamp_concurrency(10), 10)
		self.assertEqual(safety.clamp_concurrency(99), 10)

	def test_check_branch_nodes_finds_unsafe_parallel_and_loop_members(self):
		nodes = [
			{"id": "p", "type": "parallel", "config": {"branches": [["a"], ["d"]], "join": "all"}},
			{
				"id": "f",
				"type": "foreach",
				"config": {"mode": "parallel", "body": ["d"], "items": {"$from": "input.x"}},
			},
			{"id": "seq", "type": "foreach", "config": {"body": ["d"]}},  # sequential loops may hold any step
			_t("a", 1),
			{"id": "d", "type": "doc.get", "config": {}},
		]
		problems = safety.check_branch_nodes(nodes)
		self.assertEqual(
			{(owner, field) for owner, field, _ in problems},
			{("p", "config.branches[1]"), ("f", "config.body")},
		)

	def test_hard_max_concurrency_is_enforced_at_validation(self):
		nodes = [
			{
				"id": "p",
				"type": "parallel",
				"config": {"branches": [["a"]], "join": "all", "max_concurrency": 11},
			},
			_t("a", 1),
		]
		self.assertEqual([f for _, f, _ in safety.check_branch_nodes(nodes)], ["config.max_concurrency"])

	def test_flag_fails_closed(self):
		with patch("frappe.db.get_single_value", side_effect=RuntimeError("no db")):
			self.assertFalse(safety.parallel_enabled())


class TestContext(unittest.TestCase):
	def test_fork_is_isolated_both_ways(self):
		parent = _ctx({"a": {"n": 1}})
		parent.record_output("s1", {"v": 1})
		child = pctx.fork_context(parent)
		child.data["a"]["n"] = 2
		child.record_output("s2", 5)
		self.assertEqual(parent.data["a"]["n"], 1)
		self.assertNotIn("s2", parent.node_outputs)
		self.assertEqual(child.node_outputs["s1"], {"v": 1})

	def test_merge_is_in_given_order(self):
		parent = _ctx()
		pctx.merge_outputs(parent, [{"a": 1, "x": "first"}, {"b": 2, "x": "second"}])
		self.assertEqual(parent.node_outputs, {"a": 1, "b": 2, "x": "second"})


# ---------------------------------------------------------------------------
# executor core (fake clock-free: sleeps are tens of milliseconds)
# ---------------------------------------------------------------------------


def _branch_graph(n):
	nodes = [{"id": f"b{i}", "type": "transform", "config": {}} for i in range(n)]
	return nodes, {node["id"]: node for node in nodes}


def _par(branches, **extra):
	return {"id": "par", "type": "parallel", "config": {"branches": branches, "join": "all", **extra}}


class TestExecutorCore(unittest.TestCase):
	def call(self, branches, by_id, run_node, **config):
		node = _par(branches, **config)
		extra = {k: config.pop(k) for k in ("is_cancelled", "enabled") if k in config}
		ctx = config.pop("ctx", None) or _ctx()
		node = _par(branches, **config)
		return pexec.exec_parallel(
			_run(),
			node,
			node["config"],
			ctx,
			by_id=by_id,
			run_node=run_node,
			poll_s=0.01,
			grace_s=0.5,
			**{"enabled": lambda: True, **extra},
		), ctx

	def test_three_branches_finish_in_branch_order_regardless_of_completion_order(self):
		_, by_id = _branch_graph(3)
		delays = {"b0": 0.12, "b1": 0.01, "b2": 0.06}

		def run_node(node, ctx):
			time.sleep(delays[node["id"]])
			return _ok(node["id"].upper())

		result, ctx = self.call([["b0"], ["b1"], ["b2"]], by_id, run_node)
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["output"], ["B0", "B1", "B2"])
		self.assertEqual([b["status"] for b in result["branches"]], ["success"] * 3)
		self.assertEqual(ctx.node_outputs["b1"], "B1")
		self.assertEqual(ctx.node_outputs["par"], ["B0", "B1", "B2"])  # the node's own namespaced key

	def test_branch_steps_run_off_the_calling_thread_and_never_share_context(self):
		_, by_id = _branch_graph(3)
		seen = []

		def run_node(node, ctx):
			seen.append(
				(threading.current_thread() is threading.main_thread(), ctx)
			)  # keep refs: ids are reused after GC
			ctx.data["leak"] = node["id"]
			return _ok(1)

		_, parent = self.call([["b0"], ["b1"], ["b2"]], by_id, run_node)
		self.assertTrue(all(not main for main, _ in seen))
		self.assertEqual(len({id(c) for _, c in seen}), 3)
		self.assertNotIn("leak", parent.data)

	def test_a_branch_chain_follows_next_and_a_condition_target(self):
		by_id = {
			"a": {"id": "a", "type": "transform", "config": {}, "next": "c"},
			"c": {"id": "c", "type": "condition", "config": {}},
			"yes": {"id": "yes", "type": "transform", "config": {}},
			"no": {"id": "no", "type": "transform", "config": {}},
		}
		visited = []

		def run_node(node, ctx):
			visited.append(node["id"])
			return {**_ok(node["id"]), "next_node_id": "yes"} if node["id"] == "c" else _ok(node["id"])

		result, _ = self.call([["a"]], by_id, run_node)
		self.assertEqual(visited, ["a", "c", "yes"])
		self.assertEqual(result["output"], ["yes"])

	def test_failure_fails_the_node_and_names_the_branch(self):
		_, by_id = _branch_graph(3)

		def run_node(node, ctx):
			return {"status": "failed", "error": "boom"} if node["id"] == "b1" else _ok(node["id"])

		result, _ = self.call([["b0"], ["b1"], ["b2"]], by_id, run_node)
		self.assertEqual(result["status"], "failed")
		self.assertIn("branch 2", result["error"])
		self.assertIn("boom", result["error"])
		self.assertEqual(result["branches"][1]["status"], "failed")

	def test_on_branch_error_continue_tolerates_failures_and_keeps_order(self):
		_, by_id = _branch_graph(3)

		def run_node(node, ctx):
			return {"status": "failed", "error": "boom"} if node["id"] == "b1" else _ok(node["id"])

		result, _ = self.call([["b0"], ["b1"], ["b2"]], by_id, run_node, on_branch_error="continue")
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["output"], ["b0", None, "b2"])
		self.assertEqual([b["status"] for b in result["branches"]], ["success", "failed", "success"])

	def test_join_any_succeeds_when_one_branch_does(self):
		_, by_id = _branch_graph(2)

		def run_node(node, ctx):
			return {"status": "failed", "error": "slow fail"} if node["id"] == "b0" else _ok("fast")

		result, _ = self.call(
			[["b0"], ["b1"]], by_id, run_node, join="any", on_branch_error="continue", max_concurrency=2
		)
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["output"][1], "fast")

	def test_join_first_n(self):
		_, by_id = _branch_graph(3)
		result, _ = self.call(
			[["b0"], ["b1"], ["b2"]], by_id, lambda n, c: _ok(n["id"]), join="first_n", first_n=2
		)
		self.assertEqual(result["status"], "success")
		self.assertGreaterEqual(sum(1 for b in result["branches"] if b["status"] == "success"), 2)

	def test_max_concurrency_caps_running_branches(self):
		_, by_id = _branch_graph(8)
		live, peak, lock = [0], [0], threading.Lock()

		def run_node(node, ctx):
			with lock:
				live[0] += 1
				peak[0] = max(peak[0], live[0])
			time.sleep(0.03)
			with lock:
				live[0] -= 1
			return _ok(1)

		result, _ = self.call([[f"b{i}"] for i in range(8)], by_id, run_node, max_concurrency=2)
		self.assertEqual(result["status"], "success")
		self.assertLessEqual(peak[0], 2)

	def test_hard_cap_applies_even_when_the_graph_asks_for_more(self):
		_, by_id = _branch_graph(20)
		live, peak, lock = [0], [0], threading.Lock()

		def run_node(node, ctx):
			with lock:
				live[0] += 1
				peak[0] = max(peak[0], live[0])
			time.sleep(0.02)
			with lock:
				live[0] -= 1
			return _ok(1)

		node = _par([[f"b{i}"] for i in range(20)], max_concurrency=99, max_parallel_calls=20)
		result = pexec.exec_parallel(
			_run(),
			node,
			node["config"],
			_ctx(),
			by_id=by_id,
			run_node=run_node,
			enabled=lambda: True,
			poll_s=0.01,
		)
		self.assertEqual(result["status"], "success")
		self.assertLessEqual(peak[0], safety.HARD_MAX_CONCURRENCY)

	def test_more_branches_than_the_flow_allows_fails_closed_before_any_branch_starts(self):
		_, by_id = _branch_graph(3)
		ran = []
		node = _par([["b0"], ["b1"], ["b2"]])
		result = pexec.exec_parallel(
			_run(),
			node,
			node["config"],
			_ctx(),
			by_id=by_id,
			run_node=lambda n, c: ran.append(1) or _ok(1),
			enabled=lambda: True,
			limits={"max_parallel_calls": 2},
			poll_s=0.01,
		)
		self.assertEqual(result["status"], "failed")
		self.assertIn("allows 2", result["error"])
		self.assertEqual(ran, [])

	def test_flag_off_fails_closed_without_running_anything(self):
		_, by_id = _branch_graph(1)
		ran = []
		result, _ = self.call([["b0"]], by_id, lambda n, c: ran.append(1) or _ok(1), enabled=lambda: False)
		self.assertEqual(result["status"], "failed")
		self.assertIn("turned off", result["error"])
		self.assertEqual(ran, [])

	def test_a_db_touching_step_forced_past_validation_fails_closed_and_never_runs_on_a_thread(self):
		by_id = {
			"ok": {"id": "ok", "type": "transform", "config": {}},
			"d": {"id": "d", "type": "doc.update", "config": {}},
		}
		ran = []
		result, _ = self.call([["ok"], ["d"]], by_id, lambda n, c: ran.append(n["id"]) or _ok(1))
		self.assertEqual(result["status"], "failed")
		self.assertIn("cannot run inside a parallel branch", result["error"])
		self.assertEqual(ran, [])  # refused before any branch started

	def test_an_unsafe_step_reached_through_on_error_is_refused_inside_the_branch(self):
		by_id = {
			"a": {"id": "a", "type": "transform", "config": {}, "on_error": "d"},
			"d": {"id": "d", "type": "doc.update", "config": {}},
		}
		ran = []

		def run_node(node, ctx):
			ran.append(node["id"])
			return {"status": "failed", "error": "x"}

		result, _ = self.call([["a"]], by_id, run_node)
		self.assertEqual(result["status"], "failed")
		self.assertEqual(ran, ["a"])

	def test_frappe_db_is_unreachable_from_a_worker_thread(self):
		"""The thread-safety rule, observed: a step that reached for the database would fail, not write."""
		outcome = {}

		def probe():
			try:
				frappe.db.sql("select 1")
				outcome["reached"] = True
			except Exception:  # noqa: BLE001
				outcome["reached"] = False

		t = threading.Thread(target=probe)
		t.start()
		t.join()
		self.assertFalse(outcome["reached"])

	def test_a_crashing_step_fails_its_branch_only(self):
		_, by_id = _branch_graph(2)

		def run_node(node, ctx):
			if node["id"] == "b0":
				raise RuntimeError("secret internals")  # noqa: TRY003
			return _ok("fine")

		result, _ = self.call([["b0"], ["b1"]], by_id, run_node, on_branch_error="continue")
		self.assertEqual(result["output"], [None, "fine"])
		self.assertNotIn("secret internals", json.dumps(result))

	def test_cancel_mid_run_returns_a_paused_outcome_within_the_budget(self):
		_, by_id = _branch_graph(3)
		started = threading.Event()
		stop = threading.Event()

		def run_node(node, ctx):
			started.set()
			stop.wait(10)  # a long step: only the cancel can end this run early
			return _ok(1)

		polls = []

		def is_cancelled():
			polls.append(1)
			return started.is_set()

		run = _run()
		node = _par([["b0"], ["b1"], ["b2"]])
		t0 = time.monotonic()
		try:
			result = pexec.exec_parallel(
				run,
				node,
				node["config"],
				_ctx(),
				by_id=by_id,
				run_node=run_node,
				enabled=lambda: True,
				is_cancelled=is_cancelled,
				poll_s=0.02,
				grace_s=0.3,
			)
		finally:
			stop.set()
		self.assertIsInstance(result, Outcome)
		self.assertTrue(result.is_paused)
		self.assertEqual(run.status, "Cancelled")
		self.assertLess(time.monotonic() - t0, 5.0)  # N = 5 s

	def test_cancel_stops_later_steps_of_a_branch(self):
		by_id = {
			"a": {"id": "a", "type": "transform", "config": {}, "next": "b"},
			"b": {"id": "b", "type": "transform", "config": {}},
		}
		ran = []
		gate = threading.Event()

		def run_node(node, ctx):
			ran.append(node["id"])
			gate.wait(0.5)
			return _ok(1)

		node = _par([["a"]])
		pexec.exec_parallel(
			_run(),
			node,
			node["config"],
			_ctx(),
			by_id=by_id,
			run_node=run_node,
			enabled=lambda: True,
			is_cancelled=lambda: True,
			poll_s=0.01,
			grace_s=1.0,
		)
		time.sleep(0.6)
		self.assertEqual(ran, ["a"])


class TestParallelForeachCore(unittest.TestCase):
	def run_loop(self, items, run_node, by_id=None, **config):
		cfg = {
			"mode": "parallel",
			"items": {"$from": "input.items"},
			"body": ["w"],
			"max_iterations": 100,
			"on_item_error": "fail",
			"collect": {"$from": "w"},
			**config,
		}
		node = {"id": "each", "type": "foreach", "config": cfg}
		by_id = by_id or {"w": {"id": "w", "type": "transform", "config": {}}}
		return pexec.exec_parallel_foreach(
			_run(),
			node,
			cfg,
			_ctx(),
			items,
			by_id=by_id,
			run_node=run_node,
			enabled=lambda: True,
			poll_s=0.01,
			grace_s=0.5,
		)

	def test_fifty_items_with_four_workers_are_ordered_and_complete(self):
		live, peak, lock = [0], [0], threading.Lock()

		def run_node(node, ctx):
			with lock:
				live[0] += 1
				peak[0] = max(peak[0], live[0])
			time.sleep(0.002 * (ctx.foreach_frames[-1]["index"] % 5))
			with lock:
				live[0] -= 1
			return _ok(ctx.foreach_frames[-1]["item"] * 2)

		result = self.run_loop(list(range(50)), run_node, max_concurrency=4)
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["output"], [i * 2 for i in range(50)])
		self.assertLessEqual(peak[0], 4)
		self.assertGreater(peak[0], 1)

	def test_item_and_index_variables_are_private_to_each_item(self):
		seen = {}

		def run_node(node, ctx):
			seen[ctx.data["index"]] = (ctx.data["item"], ctx.reference_roots()["foreach"]["index"])
			return _ok(ctx.data["item"])

		self.run_loop(["a", "b", "c"], run_node)
		self.assertEqual(seen, {0: ("a", 0), 1: ("b", 1), 2: ("c", 2)})

	def test_on_item_error_fail_stops_and_names_the_item(self):
		def run_node(node, ctx):
			return {"status": "failed", "error": "bad"} if ctx.data["item"] == 3 else _ok(ctx.data["item"])

		result = self.run_loop(list(range(10)), run_node, max_concurrency=2)
		self.assertEqual(result["status"], "failed")
		self.assertIn("item 4", result["error"])

	def test_on_item_error_skip_drops_the_item_keeps_order(self):
		def run_node(node, ctx):
			return {"status": "failed", "error": "bad"} if ctx.data["item"] % 2 else _ok(ctx.data["item"])

		result = self.run_loop(list(range(6)), run_node, on_item_error="skip")
		self.assertEqual(result["status"], "success")
		self.assertEqual(result["output"], [0, 2, 4])
		self.assertEqual([s["index"] for s in result["skipped"]], [1, 3, 5])

	def test_db_touching_body_is_refused_and_never_run(self):
		ran = []
		result = self.run_loop(
			[1, 2],
			lambda n, c: ran.append(1) or _ok(1),
			by_id={"w": {"id": "w", "type": "doc.update", "config": {}}},
		)
		self.assertEqual(result["status"], "failed")
		self.assertEqual(ran, [])

	def test_empty_list_and_flag_off(self):
		self.assertEqual(self.run_loop([], lambda n, c: _ok(1))["output"], [])
		cfg = {"mode": "parallel", "body": ["w"], "collect": None}
		off = pexec.exec_parallel_foreach(
			_run(),
			{"id": "e"},
			cfg,
			_ctx(),
			[1],
			by_id={},
			run_node=lambda n, c: _ok(1),
			enabled=lambda: False,
		)
		self.assertEqual(off["status"], "failed")

	def test_the_last_item_leaves_its_outputs_like_a_sequential_loop(self):
		ctx = _ctx()
		cfg = {"mode": "parallel", "body": ["w"], "collect": {"$from": "w"}, "items": []}
		node = {"id": "each", "type": "foreach", "config": cfg}
		pexec.exec_parallel_foreach(
			_run(),
			node,
			cfg,
			ctx,
			[1, 2, 3],
			by_id={"w": {"id": "w", "type": "transform", "config": {}}},
			run_node=lambda n, c: _ok(c.data["item"]),
			enabled=lambda: True,
			poll_s=0.01,
		)
		self.assertEqual(ctx.node_outputs["w"], 3)


# ---------------------------------------------------------------------------
# engine wiring (real transform steps, real engine functions, no run document)
# ---------------------------------------------------------------------------


def _settings_for(nodes, data=None):
	graph = {
		"schema_version": "1.0.0",
		"profile": "flow",
		"entry": nodes[0]["id"],
		"nodes": nodes,
		"contract": {"limits": dict(LIMITS)},
	}
	return flow_engine.FlowRunContext(context=GraphContext(data or {}), version=PinnedVersion.pin(graph))


class TestEngineWiring(unittest.TestCase):
	def test_parallel_is_a_registered_executor_and_loop_type(self):
		self.assertIn("parallel", flow_engine._NODE_EXECUTORS)
		self.assertIn("parallel", flow_engine._loop_node_types())

	def test_flag_off_parallel_is_not_a_flow_step_type(self):
		with patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=False):
			self.assertNotIn("parallel", get_flow_node_types())
		self.assertNotIn("parallel", FLOW_NODE_TYPES)
		with patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=True):
			self.assertIn("parallel", get_flow_node_types())

	def _par_nodes(self):
		return [
			{
				"id": "par",
				"type": "parallel",
				"config": {"branches": [["b1"], ["b2"], ["b3"]], "join": "all"},
			},
			_t("b1", "one"),
			_t("b2", {"$from": "input.name"}),
			_t("b3", "three"),
		]

	def test_exec_parallel_three_transform_branches_ordered(self):
		nodes = self._par_nodes()
		settings = _settings_for(nodes, {"name": "two"})
		with (
			patch.object(flow_engine, "run_cancelled", return_value=False),
			patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=True),
		):
			result = flow_engine._exec_parallel(_run(), nodes[0], nodes[0]["config"], settings)
		self.assertEqual(result["status"], "success", result)
		self.assertEqual(result["output"], ["one", "two", "three"])
		self.assertEqual(settings.context.node_outputs["b2"], "two")

	def test_exec_parallel_flag_off_refuses(self):
		nodes = self._par_nodes()
		settings = _settings_for(nodes)
		with patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=False):
			result = flow_engine._exec_parallel(_run(), nodes[0], nodes[0]["config"], settings)
		self.assertEqual(result["status"], "failed")

	def test_exec_parallel_uses_the_contract_parallel_limit(self):
		nodes = self._par_nodes()
		settings = _settings_for(nodes)
		settings.version.graph["contract"]["limits"]["max_parallel_calls"] = 2
		with (
			patch.object(flow_engine, "run_cancelled", return_value=False),
			patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=True),
		):
			result = flow_engine._exec_parallel(_run(), nodes[0], nodes[0]["config"], settings)
		self.assertEqual(result["status"], "failed")
		self.assertIn("allows 2", result["error"])

	def test_foreach_mode_parallel_routes_to_the_parallel_executor(self):
		loop = {
			"id": "each",
			"type": "foreach",
			"config": {
				"mode": "parallel",
				"items": {"$from": "input.nums"},
				"body": ["w"],
				"max_iterations": 10,
				"on_item_error": "fail",
				"collect": {"$from": "w"},
				"max_concurrency": 3,
			},
		}
		body = {
			"id": "w",
			"type": "transform",
			"config": {"op": "coalesce", "input": {"values": [{"$from": "foreach.item"}]}},
		}
		settings = _settings_for([loop, body], {"nums": [5, 6, 7, 8]})
		with (
			patch.object(flow_engine, "run_cancelled", return_value=False),
			patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=True),
			patch.object(flow_engine, "_persist_context"),
		):
			result = flow_engine._exec_foreach(_run(), loop, loop["config"], settings)
		self.assertEqual(result["status"], "success", result)
		self.assertEqual(result["output"], [5, 6, 7, 8])

	def test_sequential_foreach_is_unchanged_when_mode_is_absent_or_sequential(self):
		for mode in (None, "sequential"):
			cfg = {
				"items": {"$from": "input.nums"},
				"body": ["w"],
				"max_iterations": 10,
				"on_item_error": "fail",
				"collect": {"$from": "w"},
			}
			if mode:
				cfg["mode"] = mode
			loop = {"id": "each", "type": "foreach", "config": cfg}
			body = {
				"id": "w",
				"type": "transform",
				"config": {"op": "coalesce", "input": {"values": [{"$from": "foreach.item"}]}},
			}
			settings = _settings_for([loop, body], {"nums": [1, 2, 3]})
			with (
				patch.object(flow_engine, "_persist_context"),
				patch("huf.ai.flow.parallel.executor.exec_parallel_foreach") as par,
			):
				result = flow_engine._exec_foreach(_run(), loop, cfg, settings)
			par.assert_not_called()
			self.assertEqual(result["output"], [1, 2, 3])

	def test_pure_runner_refuses_other_step_types(self):
		runner = flow_engine._pure_node_runner(_settings_for([_t("x", 1)]))
		out = runner({"id": "d", "type": "doc.update", "config": {}}, _ctx())
		self.assertEqual(out["status"], "failed")


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------


def _flow_graph(nodes, entry="par"):
	return {
		"schema_version": "1.0.0",
		"profile": "flow",
		"fingerprint": "0" * 64,
		"entry": "start",
		"nodes": [
			{
				"id": "start",
				"type": "trigger.webhook",
				"config": {"method": "POST", "secret": "test-webhook-secret-0123456789abcdef"},
				"next": entry,
			},
			*nodes,
		],
		"contract": CONTRACT,
	}


class TestValidation(unittest.TestCase):
	def parallel_graph(self, member_type="transform", **cfg):
		member = (
			_t("b1", 1)
			if member_type == "transform"
			else {"id": "b1", "type": member_type, "config": {"doctype": "User", "name": "Administrator"}}
		)
		par = {
			"id": "par",
			"type": "parallel",
			"config": {"branches": [["b1"], ["b2"]], "join": "all", **cfg},
			"next": "end",
		}
		return _flow_graph(
			[par, member, _t("b2", 2), {"id": "end", "type": "output", "config": {"value": 1}}]
		)

	def codes(self, graph, mode="publish"):
		with patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=self.flag):
			return [(e.code, e.node_id) for e in validate_graph(graph, "flow", mode=mode).errors]

	flag = True

	def test_flag_on_allowed_branches_validate(self):
		self.assertEqual(self.codes(self.parallel_graph()), [])

	def test_flag_on_db_touching_branch_is_refused_at_publish(self):
		codes = self.codes(self.parallel_graph("doc.get"))
		self.assertIn(("PARALLEL_BRANCH_UNSAFE", "par"), codes)

	def test_flag_on_hard_max_concurrency_is_refused(self):
		self.assertIn(("PARALLEL_BRANCH_UNSAFE", "par"), self.codes(self.parallel_graph(max_concurrency=11)))

	def test_flag_off_parallel_node_is_refused(self):
		self.flag = False
		try:
			self.assertIn(("PROFILE_VIOLATION", "par"), self.codes(self.parallel_graph()))
		finally:
			self.flag = True

	def _loop_graph(self, mode, body_type="transform"):
		body = (
			_t("w", {"$from": "foreach.item"})
			if body_type == "transform"
			else {"id": "w", "type": body_type, "config": {"doctype": "User", "name": "x"}}
		)
		loop = {
			"id": "par",
			"type": "foreach",
			"config": {
				"items": {"$from": "input.items"},
				"body": ["w"],
				"max_iterations": 10,
				"on_item_error": "fail",
				"collect": {"$from": "w"},
				**({"mode": mode} if mode else {}),
			},
			"next": "end",
		}
		return _flow_graph([loop, body, {"id": "end", "type": "output", "config": {"value": 1}}])

	def test_parallel_loop_flag_on_ok_and_unsafe_body_refused(self):
		self.assertEqual(self.codes(self._loop_graph("parallel")), [])
		self.assertIn(("PARALLEL_BRANCH_UNSAFE", "par"), self.codes(self._loop_graph("parallel", "doc.get")))

	def test_sequential_loop_may_hold_any_step_regardless_of_the_flag(self):
		self.flag = False
		try:
			self.assertNotIn(
				"PARALLEL_BRANCH_UNSAFE", [c for c, _ in self.codes(self._loop_graph(None, "doc.get"))]
			)
			self.assertNotIn("PARALLEL_DISABLED", [c for c, _ in self.codes(self._loop_graph("sequential"))])
		finally:
			self.flag = True

	def test_parallel_loop_flag_off_is_refused(self):
		self.flag = False
		try:
			self.assertIn(("PARALLEL_DISABLED", "par"), self.codes(self._loop_graph("parallel")))
		finally:
			self.flag = True

	def test_procedure_profile_rejects_parallel_loop_mode(self):
		graph = {
			"schema_version": "1.0.0",
			"profile": "procedure",
			"fingerprint": "0" * 64,
			"entry": "each",
			"nodes": [
				{
					"id": "each",
					"type": "foreach",
					"config": {
						"items": {"$from": "input.items"},
						"body": ["w"],
						"max_iterations": 3,
						"on_item_error": "fail",
						"collect": {"$from": "w"},
						"mode": "parallel",
					},
				},
				{"id": "w", "type": "transform", "config": {"op": "coalesce", "input": {"values": [1]}}},
			],
			"contract": CONTRACT,
		}
		self.assertIn("PARALLEL_BRANCH_UNSAFE", [e.code for e in validate_graph(graph, "procedure").errors])

	def test_error_copy_is_plain(self):
		from huf.ai.graph.error_copy import describe_errors

		graph = self.parallel_graph("doc.get")
		with patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=True):
			errors = validate_graph(graph, "flow", mode="publish").errors
		text = describe_errors(graph, errors)
		self.assertIn("cannot run inside a parallel branch", text)
		self.assertNotIn("PARALLEL_", text)


class TestRunShapeAndCatalog(unittest.TestCase):
	def test_step_meta_marks_parallel_nodes_and_loops(self):
		from huf.ai.flow.runs.shape import step_meta_from

		graph = {
			"nodes": [
				{"id": "par", "type": "parallel", "config": {"branches": [["a", "b"], ["c"]]}},
				{"id": "each", "type": "foreach", "config": {"body": ["w"], "mode": "parallel"}},
				{"id": "seq", "type": "foreach", "config": {"body": ["w"]}},
			]
		}
		meta = step_meta_from(graph)
		self.assertEqual(meta["par"]["branches"], [["a", "b"], ["c"]])
		self.assertTrue(meta["par"]["parallel"])
		self.assertTrue(meta["each"]["parallel"])
		self.assertNotIn("parallel", meta["seq"])

	def test_catalog_hides_parallel_when_flag_is_off(self):
		from huf.ai.flow.support.node_schemas import build_node_schemas

		with patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=False):
			self.assertNotIn("parallel", build_node_schemas())
		with patch("huf.ai.flow.parallel.safety.parallel_enabled", return_value=True):
			self.assertIn("parallel", build_node_schemas())


# ---------------------------------------------------------------------------
# bench: a real run through the real engine
# ---------------------------------------------------------------------------


class TestFlowParallelBench(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._flows = []
		self._flag_before = frappe.db.get_single_value("Agent Settings", "flow_parallel_enabled")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Agent Settings", "flow_parallel_enabled", self._flag_before or 0)
		for flow_id in self._flows:
			frappe.db.delete("Agent Flow Run", {"flow_id": flow_id})
			if frappe.db.exists("Flow Definition", flow_id):
				frappe.delete_doc("Flow Definition", flow_id, ignore_permissions=True, force=True)
		frappe.db.commit()

	def _flag(self, on):
		frappe.db.set_single_value("Agent Settings", "flow_parallel_enabled", 1 if on else 0)
		frappe.db.commit()

	def _save(self, graph):
		from huf.ai.flow import api as flow_api

		flow_id = f"_test-par-{frappe.generate_hash(length=8)}"
		self._flows.append(flow_id)
		flow_api.save_flow_definition(flow_id, graph)
		return flow_id

	def _run_flow(self, flow_id, payload=None):
		run = flow_engine.create_flow_run(flow_id, payload=payload or {}, trigger_type="Webhook")
		flow_engine.run_flow(run.name)
		run.reload()
		return run

	def test_setting_exists_default_off_and_system_manager_only(self):
		field = frappe.get_meta("Agent Settings").get_field("flow_parallel_enabled")
		self.assertEqual((field.fieldtype, str(field.default), field.permlevel), ("Check", "0", 1))

	def test_parallel_flow_runs_with_ordered_outputs_and_complete_step_records(self):
		self._flag(True)
		graph = _flow_graph(
			[
				{
					"id": "par",
					"type": "parallel",
					"config": {"branches": [["b1"], ["b2"], ["b3"]], "join": "all"},
					"next": "end",
				},
				_t("b1", "one"),
				_t("b2", {"$from": "input.name"}),
				_t("b3", "three"),
				{"id": "end", "type": "output", "config": {"value": {"$from": "par"}}},
			]
		)
		run = self._run_flow(self._save(graph), {"name": "two"})
		self.assertEqual(run.status, "Success", run.last_error)
		outputs = json.loads(run.context_json)[flow_engine.NODE_OUTPUTS_KEY]
		self.assertEqual(
			outputs["par"]["output"] if isinstance(outputs["par"], dict) else outputs["par"],
			["one", "two", "three"],
		)
		for step in ("par", "end"):
			self.assertIn(step, outputs)

	def test_flag_off_refuses_to_save_a_parallel_flow_with_a_readable_message(self):
		self._flag(False)
		graph = _flow_graph(
			[
				{
					"id": "par",
					"type": "parallel",
					"config": {"branches": [["b1"]], "join": "all"},
					"next": "end",
				},
				_t("b1", 1),
				{"id": "end", "type": "output", "config": {"value": 1}},
			]
		)
		with self.assertRaises(frappe.ValidationError) as caught:
			self._save(graph)
		self.assertIn("flows do not support", str(caught.exception))

	def test_publish_refuses_a_db_touching_branch(self):
		self._flag(True)
		graph = _flow_graph(
			[
				{
					"id": "par",
					"type": "parallel",
					"config": {"branches": [["b1"], ["b2"]], "join": "all"},
					"next": "end",
				},
				{"id": "b1", "type": "doc.get", "config": {"doctype": "User", "name": "Administrator"}},
				_t("b2", 2),
				{"id": "end", "type": "output", "config": {"value": 1}},
			]
		)
		flow_id = self._save(graph)  # a draft may be unfinished
		doc = frappe.get_doc("Flow Definition", flow_id)
		doc.status = "Active"
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		self.assertIn("cannot run inside a parallel branch", str(caught.exception))

	def test_forced_past_validation_a_db_node_fails_closed_without_touching_the_db(self):
		"""A graph that skipped validation (flag on, doc.get in a branch) fails the run; nothing is read or written."""
		self._flag(True)
		graph = _flow_graph(
			[
				{
					"id": "par",
					"type": "parallel",
					"config": {"branches": [["b1"], ["b2"]], "join": "all"},
					"next": "end",
				},
				{"id": "b1", "type": "doc.get", "config": {"doctype": "User", "name": "Administrator"}},
				_t("b2", 2),
				{"id": "end", "type": "output", "config": {"value": 1}},
			]
		)
		flow_id = self._save(graph)
		doc_get = MagicMock()
		with self.assertRaises(frappe.ValidationError):  # the run itself is refused first
			self._run_flow(flow_id)
		with (
			patch("huf.ai.graph.validation.flow_validation.check_runnable"),
			patch.dict(flow_engine._NODE_EXECUTORS, {"doc.get": doc_get}),
		):
			run = self._run_flow(flow_id)  # ... and with that gate bypassed the executor still fails closed
		doc_get.assert_not_called()
		self.assertEqual(run.status, "Failed")
		self.assertIn("cannot run inside a parallel branch", run.last_error or "")

	def test_flag_turned_off_after_publish_fails_the_run_closed(self):
		self._flag(True)
		graph = _flow_graph(
			[
				{
					"id": "par",
					"type": "parallel",
					"config": {"branches": [["b1"]], "join": "all"},
					"next": "end",
				},
				_t("b1", 1),
				{"id": "end", "type": "output", "config": {"value": 1}},
			]
		)
		flow_id = self._save(graph)
		self._flag(False)
		with self.assertRaises(frappe.ValidationError):  # a new run is refused
			self._run_flow(flow_id)
		with patch(
			"huf.ai.graph.validation.flow_validation.check_runnable"
		):  # the executor refuses on its own as well
			run = self._run_flow(flow_id)
		self.assertEqual(run.status, "Failed")
		self.assertIn("turned off", run.last_error or "")

	def test_parallel_foreach_fifty_items_ordered_collect(self):
		self._flag(True)
		loop = {
			"id": "par",
			"type": "foreach",
			"config": {
				"mode": "parallel",
				"max_concurrency": 4,
				"items": {"$from": "input.items"},
				"body": ["w"],
				"max_iterations": 100,
				"on_item_error": "fail",
				"collect": {"$from": "w"},
			},
			"next": "end",
		}
		graph = _flow_graph(
			[
				loop,
				_t("w", {"$from": "foreach.item"}),
				{"id": "end", "type": "output", "config": {"value": {"$from": "par"}}},
			]
		)
		run = self._run_flow(self._save(graph), {"items": list(range(50))})
		self.assertEqual(run.status, "Success", run.last_error)
		record = json.loads(run.context_json)[flow_engine.NODE_OUTPUTS_KEY]["par"]
		self.assertEqual(record["output"] if isinstance(record, dict) else record, list(range(50)))

	def test_flag_off_existing_sequential_flows_run_unchanged(self):
		self._flag(False)
		loop = {
			"id": "par",
			"type": "foreach",
			"config": {
				"items": {"$from": "input.items"},
				"body": ["w"],
				"max_iterations": 100,
				"on_item_error": "fail",
				"collect": {"$from": "w"},
			},
			"next": "end",
		}
		graph = _flow_graph(
			[
				loop,
				_t("w", {"$from": "foreach.item"}),
				{"id": "end", "type": "output", "config": {"value": {"$from": "par"}}},
			]
		)
		run = self._run_flow(self._save(graph), {"items": [3, 1, 2]})
		self.assertEqual(run.status, "Success", run.last_error)
		record = json.loads(run.context_json)[flow_engine.NODE_OUTPUTS_KEY]["par"]
		self.assertEqual(record["output"] if isinstance(record, dict) else record, [3, 1, 2])

	def test_parallel_loop_refused_at_save_with_flag_off(self):
		self._flag(False)
		loop = {
			"id": "par",
			"type": "foreach",
			"config": {
				"mode": "parallel",
				"items": {"$from": "input.items"},
				"body": ["w"],
				"max_iterations": 100,
				"on_item_error": "fail",
				"collect": {"$from": "w"},
			},
			"next": "end",
		}
		graph = _flow_graph([loop, _t("w", 1), {"id": "end", "type": "output", "config": {"value": 1}}])
		flow_id = self._save(graph)  # a draft saves; going Active is refused
		doc = frappe.get_doc("Flow Definition", flow_id)
		doc.status = "Active"
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)
