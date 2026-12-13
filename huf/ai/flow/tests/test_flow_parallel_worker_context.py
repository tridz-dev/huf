# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Parallel branch steps that need the database, a tool or an agent (opt-in worker context).

Unit tests only: ``frappe`` connection calls are patched, no site is needed.

Run with:
    python -m unittest huf.ai.flow.tests.test_flow_parallel_worker_context
"""

import contextvars
import threading
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.flow import engine as flow_engine
from huf.ai.flow.parallel import executor as pexec
from huf.ai.flow.parallel import safety
from huf.ai.flow.parallel import worker_context as wc
from huf.ai.graph.executor import GraphContext
from huf.ai.run_budget import RunBudget, peek_current_budget, set_current_budget


def _node(node_id, ntype, nxt=None, **config):
	node = {"id": node_id, "type": ntype, "config": config}
	if nxt:
		node["next"] = nxt
	return node


def _ctx_factory(**overrides):
	"""A FlowWorkerContext built with no bound site, then pointed at a fake one."""
	ctx = wc.FlowWorkerContext(SimpleNamespace(name="FR-1", flow_id="F", mode="normal", conversation="CONV"))
	ctx.site, ctx.sites_path, ctx.user, ctx.lang = "site.test", "/sites", "ops@example.com", "en"
	ctx.step_test_active = False
	for key, value in overrides.items():
		setattr(ctx, key, value)
	return ctx


class _FakeFrappe:
	"""Records the connection lifecycle the worker context drives."""

	def __init__(self):
		self.calls = []
		self.db = MagicMock()
		self.db.commit.side_effect = lambda: self.calls.append("commit")
		self.db.rollback.side_effect = lambda: self.calls.append("rollback")
		self.local = SimpleNamespace()
		self.flags = SimpleNamespace()

	def init(self, **kw):
		self.calls.append(("init", kw))

	def connect(self):
		self.calls.append("connect")

	def set_user(self, user):
		self.calls.append(("set_user", user))

	def destroy(self):
		self.calls.append("destroy")


class TestSafetyGate(unittest.TestCase):
	def test_default_keeps_thread_safe_only(self):
		self.assertEqual(safety.THREAD_SAFE_TYPES, frozenset({"transform", "condition", "validate"}))
		for ntype in safety.WORKER_STEP_TYPES:
			reason = safety.unsafe_reason({"id": "x", "type": ntype, "config": {}})
			self.assertIn("cannot run inside a parallel branch", reason)

	def test_flag_admits_worker_step_types_only(self):
		for ntype in safety.WORKER_STEP_TYPES:
			self.assertIsNone(safety.unsafe_reason({"id": "x", "type": ntype, "config": {}}, worker_steps=True))
		for ntype in ("send.message", "code.run", "flow.call", "human.approval", "state.set", "wait"):
			reason = safety.unsafe_reason({"id": "x", "type": ntype, "config": {}}, worker_steps=True)
			self.assertIsNotNone(reason, ntype)

	def test_retry_still_refused_with_flag(self):
		reason = safety.unsafe_reason(_node("x", "tool.call", retry={"attempts": 2}), worker_steps=True)
		self.assertIn("try again", reason)

	def test_check_branch_nodes_follows_flag(self):
		nodes = [
			{"id": "par", "type": "parallel", "config": {"branches": [["a"]]}},
			_node("a", "agent.run"),
		]
		self.assertEqual(len(safety.check_branch_nodes(nodes, worker_steps=False)), 1)
		self.assertEqual(safety.check_branch_nodes(nodes, worker_steps=True), [])

	def test_flag_reads_fail_closed_and_need_parallel_on(self):
		with patch.object(safety, "parallel_enabled", return_value=False):
			self.assertFalse(safety.worker_steps_enabled())
		fake_frappe = MagicMock()
		db = fake_frappe.db
		with patch.object(safety, "parallel_enabled", return_value=True), patch.dict("sys.modules", {"frappe": fake_frappe}):
			db.get_single_value.side_effect = RuntimeError("no db")
			self.assertFalse(safety.worker_steps_enabled())
			db.get_single_value.side_effect = None
			db.get_single_value.return_value = 1
			self.assertTrue(safety.worker_steps_enabled())
			db.get_single_value.return_value = 0
			self.assertFalse(safety.worker_steps_enabled())


class TestWorkerFlowRunProxy(unittest.TestCase):
	def test_reads_pass_through_writes_are_recorded_only(self):
		target = MagicMock()
		target.name = "FR-1"
		proxy = wc.WorkerFlowRunProxy(target)
		self.assertEqual(proxy.name, "FR-1")
		self.assertIsNone(proxy.conversation)
		proxy.db_set("last_agent_run", "AR-1")
		proxy.db_set({"a": 1})
		proxy.save()
		target.db_set.assert_not_called()
		target.save.assert_not_called()
		self.assertEqual(proxy.recorded_db_sets, {"last_agent_run": "AR-1", "a": 1})
		self.assertTrue(proxy._is_parallel_worker)


class TestFlowWorkerContextCall(unittest.TestCase):
	def _call(self, ctx, fn, fake):
		with patch.object(wc, "frappe", fake):
			return ctx.call(fn)

	def test_success_commits_and_destroys_with_parent_identity(self):
		fake, ctx = _FakeFrappe(), _ctx_factory(in_test=True, mute_emails=True)
		self.assertEqual(self._call(ctx, lambda: "ok", fake), "ok")
		self.assertEqual(
			fake.calls,
			[("init", {"site": "site.test", "sites_path": "/sites"}), "connect", ("set_user", "ops@example.com"), "commit", "destroy"],
		)
		self.assertEqual(fake.local.lang, "en")
		self.assertTrue(fake.flags.in_test and fake.flags.mute_emails)

	def test_flow_tool_recursion_guard_follows_the_step(self):
		fake = _FakeFrappe()
		ctx = _ctx_factory(carried_flags={"huf_flow_tool_depth": 2, "huf_flow_tool_ancestry": ["F-A", "F-B"]})
		self._call(ctx, lambda: None, fake)
		self.assertEqual(fake.flags.huf_flow_tool_depth, 2)
		self.assertEqual(fake.flags.huf_flow_tool_ancestry, ["F-A", "F-B"])
		self.assertIsNot(fake.flags.huf_flow_tool_ancestry, ctx.carried_flags["huf_flow_tool_ancestry"])

	def test_error_rolls_back_destroys_and_reraises(self):
		fake, ctx = _FakeFrappe(), _ctx_factory()

		def boom():
			raise ValueError("bad")

		with self.assertRaises(ValueError):
			self._call(ctx, boom, fake)
		self.assertIn("rollback", fake.calls)
		self.assertNotIn("commit", fake.calls)
		self.assertEqual(fake.calls[-1], "destroy")

	def test_connect_failure_still_destroys_without_rollback(self):
		fake, ctx = _FakeFrappe(), _ctx_factory()
		fake.connect = MagicMock(side_effect=RuntimeError("db down"))
		with self.assertRaises(RuntimeError):
			self._call(ctx, lambda: 1, fake)
		self.assertNotIn("rollback", fake.calls)
		self.assertEqual(fake.calls[-1], "destroy")

	def test_no_site_fails_before_touching_frappe(self):
		fake, ctx = _FakeFrappe(), _ctx_factory(site=None)
		with self.assertRaises(RuntimeError):
			self._call(ctx, lambda: 1, fake)
		self.assertEqual(fake.calls, [])

	def test_budget_is_propagated_into_a_fresh_context(self):
		budget = RunBudget(datetime.now() + timedelta(seconds=60), 10, 0, [], 0.0)
		marker = contextvars.ContextVar("marker", default="unset")
		marker.set("parent")
		fake, ctx = _FakeFrappe(), _ctx_factory(budget=budget)
		seen = {}

		def worker():
			seen["budget"] = peek_current_budget()
			seen["marker"] = marker.get()

		prior = peek_current_budget()
		set_current_budget(None)
		try:
			t = threading.Thread(target=lambda: self._call(ctx, worker, fake))
			t.start()
			t.join()
			self.assertIs(seen["budget"], budget)
			self.assertEqual(seen["marker"], "unset")  # nothing else leaks in from the parent's context
		finally:
			set_current_budget(prior)

	def test_budget_is_captured_on_the_parent_thread(self):
		budget = RunBudget(datetime.now() + timedelta(seconds=60), 10, 0, [], 0.0)
		prior = peek_current_budget()
		set_current_budget(budget)
		try:
			self.assertIs(wc.FlowWorkerContext(None).budget, budget)
		finally:
			set_current_budget(prior)

	def test_step_test_scope_is_entered_only_when_parent_was_in_one(self):
		entered = []

		class Scope:
			def __enter__(self_inner):
				entered.append("in")

			def __exit__(self_inner, *a):
				entered.append("out")

		with patch("huf.ai.flow.testrun.gate.step_test_scope", return_value=Scope()):
			self._call(_ctx_factory(step_test_active=True), lambda: None, _FakeFrappe())
			self.assertEqual(entered, ["in", "out"])
			entered.clear()
			self._call(_ctx_factory(step_test_active=False), lambda: None, _FakeFrappe())
			self.assertEqual(entered, [])


class TestRunnerAndExecutor(unittest.TestCase):
	def _settings(self):
		return flow_engine.FlowRunContext({}, flow_run=None, version=None, context=GraphContext({}))

	def test_runner_refuses_worker_types_by_default(self):
		runner = flow_engine._pure_node_runner(self._settings())
		out = runner(_node("a", "agent.run"), GraphContext({}))
		self.assertEqual(out["status"], "failed")

	def test_runner_runs_worker_type_with_proxy_and_no_conversation(self):
		seen = {}

		def fake_exec(flow_run, node, config, settings):
			seen["flow_run"], seen["conversation"] = flow_run, settings.conversation
			flow_run.db_set("last_agent_run", "AR-9")
			return {"status": "success", "output": "hi"}

		run = SimpleNamespace(name="FR-1", conversation="CONV", flow_id="F", mode="normal")
		fake = _FakeFrappe()
		with (
			patch.dict(flow_engine._NODE_EXECUTORS, {"agent.run": fake_exec}),
			patch.object(wc, "frappe", fake),
		):
			runner = flow_engine._pure_node_runner(self._settings(), run, True)
			# no bound site in unit tests: run the call inline
			with patch.object(wc.FlowWorkerContext, "call", lambda self, fn: fn()):
				out = runner(_node("a", "agent.run"), GraphContext({}))
		self.assertEqual(out, {"status": "success", "output": "hi"})
		self.assertTrue(seen["flow_run"]._is_parallel_worker)
		self.assertIsNone(seen["conversation"])
		self.assertIsNone(seen["flow_run"].conversation)
		self.assertEqual(run.conversation, "CONV")  # the real run is untouched

	def test_runner_simulates_side_effect_steps_in_a_test_run(self):
		real = MagicMock(return_value={"status": "success", "output": "REAL"})
		simulated = {"status": "success", "output": "SIMULATED"}
		run = SimpleNamespace(name="FR-T", conversation=None, flow_id="F", mode="normal", run_mode="Test")
		with (
			patch.dict(flow_engine._NODE_EXECUTORS, {"doc.create": real}),
			patch.object(flow_engine.test_gate, "is_test_run", return_value=True) as is_test,
			patch.object(flow_engine.test_gate, "simulate_node", return_value=simulated) as simulate,
			patch.object(wc.FlowWorkerContext, "call", lambda self, fn: fn()),
		):
			runner = flow_engine._pure_node_runner(self._settings(), run, True)
			out = runner(_node("a", "doc.create", doctype="ToDo"), GraphContext({}))
		self.assertEqual(out, simulated)
		real.assert_not_called()
		self.assertTrue(is_test.call_args.args[0]._is_parallel_worker)
		self.assertEqual(simulate.call_args.args[0]["id"], "a")

	def test_runner_still_refuses_unlisted_types_with_flag(self):
		runner = flow_engine._pure_node_runner(self._settings(), None, True)
		out = runner(_node("a", "send.message"), GraphContext({}))
		self.assertEqual(out["status"], "failed")

	def test_exec_parallel_gate(self):
		by_id = {"a": _node("a", "agent.run"), "b": _node("b", "transform")}
		node = {"id": "par", "type": "parallel", "config": {"branches": [["a"], ["b"]]}}

		def run_node(n, ctx):
			return {"status": "success", "output": n["id"]}

		kwargs = dict(by_id=by_id, run_node=run_node, enabled=lambda: True, poll_s=0.01)
		run = SimpleNamespace(name="FR", status="Running")
		off = pexec.exec_parallel(run, node, node["config"], GraphContext({}), **kwargs)
		self.assertEqual(off["status"], "failed")
		on = pexec.exec_parallel(run, node, node["config"], GraphContext({}), worker_steps=True, **kwargs)
		self.assertEqual(on["status"], "success")
		self.assertEqual(on["output"], ["a", "b"])  # branch order

	def test_exec_foreach_gate(self):
		by_id = {"a": _node("a", "tool.call")}
		node = {"id": "loop", "type": "foreach", "config": {"mode": "parallel", "body": ["a"]}}
		kwargs = dict(
			by_id=by_id,
			run_node=lambda n, c: {"status": "success", "output": 1},
			enabled=lambda: True,
			poll_s=0.01,
		)
		run = SimpleNamespace(name="FR", status="Running")
		self.assertEqual(
			pexec.exec_parallel_foreach(run, node, node["config"], GraphContext({}), [1, 2], **kwargs)["status"],
			"failed",
		)
		ok = pexec.exec_parallel_foreach(
			run, node, node["config"], GraphContext({}), [1, 2], worker_steps=True, **kwargs
		)
		self.assertEqual(ok["status"], "success")


if __name__ == "__main__":
	unittest.main()
