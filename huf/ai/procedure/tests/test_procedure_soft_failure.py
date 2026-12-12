# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""A tool that returns ``{"success": false}`` fails its procedure step (configurable)."""

from __future__ import annotations

import unittest

from huf.ai.graph.procedure_runtime import (
	ProcedureOutcome,
	ToolInvocation,
	execute_procedure,
)
from huf.ai.procedure.tests.test_procedure_runtime import _contract, _pin


def _invoker(tool_id, args):
	payload = {"success": False, "error": "not found: ToDo xyz"}
	return ToolInvocation(
		tool_id=tool_id, args=args, success=False, result=payload, error="tool reported failure: not found", soft_failure=True
	)


def _graph(config_extra=None, on_error=None):
	cfg = {"tool_id": "get_todo", "input": {}}
	cfg.update(config_extra or {})
	node = {"id": "fetch", "type": "tool.call", "config": cfg, "next": "out"}
	if on_error:
		node["on_error"] = on_error
	return {
		"schema_version": "1.0.0",
		"profile": "procedure",
		"entry": "fetch",
		"contract": _contract(),
		"nodes": [node, {"id": "out", "type": "output", "config": {"value": {"$from": "fetch.result"}}}],
	}


class TestSoftFailure(unittest.TestCase):
	def test_default_fails_the_step(self):
		outcome = execute_procedure(_pin(_graph()), {}, tool_invoker=_invoker)
		self.assertEqual(outcome.status, ProcedureOutcome.FAILED)
		self.assertIn("not found", outcome.error)

	def test_opt_out_keeps_the_step_completed(self):
		g = _graph({"fail_on_tool_error": False})
		outcome = execute_procedure(_pin(g), {}, tool_invoker=_invoker)
		self.assertEqual(outcome.status, ProcedureOutcome.SUCCESS)

	def test_helper_detects_dict_and_json_string(self):
		from huf.ai.graph.procedure_runtime import soft_failure_error

		self.assertEqual(soft_failure_error({"success": False, "error": "boom"}), "boom")
		self.assertEqual(soft_failure_error('{"success": false, "error": "boom"}'), "boom")
		self.assertIsNone(soft_failure_error({"success": True}))
		self.assertIsNone(soft_failure_error({"name": "x"}))
		self.assertIsNone(soft_failure_error("plain text"))
		self.assertIsNone(soft_failure_error(None))


class TestRecoveryText(unittest.TestCase):
	def test_refused_write_is_not_described_as_read_only(self):
		from huf.ai.graph.fallback import build_mid_run_fallback
		from huf.ai.tests.test_fallback import FakeInvoker, fake_classifier

		graph = {
			"schema_version": "1.0.0",
			"profile": "procedure",
			"entry": "w",
			"contract": _contract(),
			"nodes": [{"id": "w", "type": "tool.call", "config": {"tool_id": "update_ledger", "input": {}}}],
		}
		invoker = FakeInvoker({"update_ledger": {"ok": True}})
		outcome = execute_procedure(_pin(graph), {}, tool_invoker=invoker, classify_tool=fake_classifier)
		self.assertEqual(outcome.status, ProcedureOutcome.FAILED)
		self.assertEqual(invoker.calls, [])  # refused before the call: no idempotency_key
		payload = build_mid_run_fallback(
			procedure_id="p", version="v1", run="R", graph=graph, outcome=outcome, classify_tool=fake_classifier
		)
		text = " ".join(payload["safe_recovery_actions"]).lower()
		self.assertNotIn("read-only", text)
		self.assertIn("do not blindly retry", text)


class TestSchemaAcceptsOptOut(unittest.TestCase):
	def test_fail_on_tool_error_is_a_valid_tool_call_config_key(self):
		from huf.ai.graph.validator import validate_procedure_graph

		g = _graph({"fail_on_tool_error": False})
		messages = [str(e) for e in validate_procedure_graph(g).errors]
		self.assertFalse([m for m in messages if "fail_on_tool_error" in m], messages)


class TestInlineParallel(unittest.TestCase):
	def _graph(self):
		return {
			"schema_version": "1.0.0",
			"profile": "procedure",
			"entry": "par",
			"contract": _contract(),
			"nodes": [
				{
					"id": "par",
					"type": "parallel",
					"config": {"branches": [["a"], ["b"]], "join": "all"},
					"next": "out",
				},
				{"id": "a", "type": "tool.call", "config": {"tool_id": "get_a", "input": {}}},
				{"id": "b", "type": "tool.call", "config": {"tool_id": "get_b", "input": {}}},
				{"id": "out", "type": "output", "config": {"value": {"a": {"$from": "a.result"}}}},
			],
		}

	def _run(self, **kwargs):
		import threading

		threads = []

		def invoker(tool_id, args):
			threads.append(threading.get_ident())
			return ToolInvocation(tool_id=tool_id, args=args, success=True, result=tool_id)

		outcome = execute_procedure(_pin(self._graph()), {}, tool_invoker=invoker, **kwargs)
		return outcome, threads, threading.get_ident()

	def test_inline_runs_branches_on_the_calling_thread(self):
		outcome, threads, main = self._run(inline_parallel=True)
		self.assertEqual(outcome.status, ProcedureOutcome.SUCCESS)
		self.assertEqual(threads, [main, main])

	def test_default_still_uses_worker_threads(self):
		outcome, threads, main = self._run()
		self.assertEqual(outcome.status, ProcedureOutcome.SUCCESS)
		self.assertNotIn(main, threads)


class TestConfirmationGate(unittest.TestCase):
	def _graph(self, approved=None):
		cfg = {"tool_id": "send_mail", "input": {}}
		if approved is not None:
			cfg["approved"] = approved
		return {
			"schema_version": "1.0.0",
			"profile": "procedure",
			"entry": "send",
			"contract": _contract(),
			"nodes": [
				{"id": "send", "type": "tool.call", "config": cfg, "next": "out"},
				{"id": "out", "type": "output", "config": {"value": "sent"}},
			],
		}

	def _run(self, graph):
		calls = []

		def invoker(tool_id, args):
			calls.append(tool_id)
			return ToolInvocation(tool_id=tool_id, args=args, success=True, result={})

		outcome = execute_procedure(_pin(graph), {}, tool_invoker=invoker, needs_confirmation=lambda t: t == "send_mail")
		return outcome, calls

	def test_unapproved_confirmation_tool_is_refused_before_invocation(self):
		outcome, calls = self._run(self._graph())
		self.assertEqual(outcome.status, ProcedureOutcome.FAILED)
		self.assertIn("requires confirmation", outcome.error)
		self.assertEqual(calls, [])

	def test_node_approved_true_runs_the_tool(self):
		outcome, calls = self._run(self._graph(approved=True))
		self.assertEqual(outcome.status, ProcedureOutcome.SUCCESS)
		self.assertEqual(calls, ["send_mail"])
