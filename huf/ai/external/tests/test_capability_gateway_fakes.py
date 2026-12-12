# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""T0 tests for targets._run_agent slot handling with a fake cache and stubbed runners.

python -m unittest huf.ai.external.tests.test_capability_gateway_fakes
"""

import json
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from huf.ai.external import limits, targets
from huf.ai.external.capabilities import CapabilityError
from huf.ai.external.tests.test_run_cap_fake_cache import FakeCache

USER = "gw@example.com"


class NotFound(Exception):
	pass


class TestRunAgentSlots(unittest.TestCase):
	def setUp(self):
		self.cache = FakeCache()
		self.conf = {"huf_mcp_max_active_agent_runs_per_user": 1}
		self.active = set()
		fake_frappe = SimpleNamespace(
			cache=self.cache,
			conf=self.conf,
			get_all=lambda d, filters=None, pluck=None: [n for n in filters["name"][1] if n in self.active],
			get_doc=lambda *a, **k: SimpleNamespace(name="Agent X"),
		)
		self.run = MagicMock(name="run_agent_sync_chat")
		mods = {
			"huf.ai.agent.access": types.SimpleNamespace(assert_agent_access=MagicMock()),
			"huf.ai.chat_api": types.SimpleNamespace(run_agent_sync_chat=self.run),
			"huf.api.v1.endpoints.conversations": types.SimpleNamespace(_get_owned_conversation=MagicMock()),
			"huf.api.v1.errors": types.SimpleNamespace(NotFoundError=NotFound),
			"huf.api.v1.scopes": types.SimpleNamespace(require_agent_allowed=MagicMock()),
		}
		self.mods = mods
		for p in (
			patch.dict(sys.modules, mods),
			patch.object(limits, "frappe", fake_frappe),
			patch.object(targets, "frappe", fake_frappe),
			patch.object(limits, "_recount", lambda user: []),
		):
			p.start()
			self.addCleanup(p.stop)
		self.doc = SimpleNamespace(target_name="Agent X")
		self.ctx = SimpleNamespace(user=USER)

	def slots(self):
		raw = self.cache.get(limits._slot(USER))
		return json.loads(raw) if raw else []

	def test_success_swaps_token_for_run_id(self):
		self.run.return_value = {"agent_run_id": "R1", "success": True, "response": "hi"}
		self.active.add("R1")
		out = targets._run_agent(self.doc, {"input": "x"}, self.ctx)
		self.assertEqual((out["status"], out["run_id"], out["output"]), ("completed", "R1", "hi"))
		self.assertEqual(self.slots(), ["R1"])

	def test_second_call_over_cap_is_structured_error_and_runner_not_called(self):
		self.run.return_value = {"agent_run_id": "R1", "success": True, "response": "hi"}
		self.active.add("R1")
		targets._run_agent(self.doc, {"input": "x"}, self.ctx)
		self.run.reset_mock()
		with self.assertRaises(CapabilityError) as ctx:
			targets._run_agent(self.doc, {"input": "y"}, self.ctx)
		self.assertEqual(ctx.exception.code, "too_many_active_runs")
		self.run.assert_not_called()

	def test_slot_released_on_any_exception_type(self):
		for exc in (RuntimeError("boom"), KeyboardInterrupt(), SystemExit(1), CapabilityError("x", "y")):
			with self.subTest(exc=type(exc).__name__):
				self.run.side_effect = exc
				with self.assertRaises(type(exc)):
					targets._run_agent(self.doc, {"input": "x"}, self.ctx)
				self.assertEqual(self.slots(), [])
		self.run.side_effect = None
		self.run.return_value = {"agent_run_id": "R9", "success": True}
		targets._run_agent(self.doc, {"input": "x"}, self.ctx)  # slot still available

	def test_queued_and_failed_statuses(self):
		self.run.return_value = {"agent_run_id": "R1", "queued": True, "conversation_id": "C"}
		out = targets._run_agent(self.doc, {"input": "x"}, self.ctx)
		self.assertEqual((out["status"], out["conversation_id"]), ("queued", "C"))
		self.assertNotIn("error", out)

	def test_failed_run_hides_raw_error_text(self):
		self.run.return_value = {"agent_run_id": "R2", "success": False, "error": "Traceback secret-token-123"}
		out = targets._run_agent(self.doc, {"input": "x"}, self.ctx)
		self.assertEqual(out["status"], "failed")
		self.assertIsNone(out["output"])
		self.assertNotIn("secret-token-123", json.dumps(out))

	def test_unknown_conversation_refused_before_reserving(self):
		def missing(*a, **k):
			raise NotFound()

		self.mods["huf.api.v1.endpoints.conversations"]._get_owned_conversation = missing
		with self.assertRaises(CapabilityError) as ctx:
			targets._run_agent(self.doc, {"input": "x", "conversation_id": "NOPE"}, self.ctx)
		self.assertEqual(ctx.exception.code, "invalid_arguments")
		self.assertEqual(self.slots(), [])
		self.run.assert_not_called()

	def test_scope_denial_does_not_reserve(self):
		def deny(*a, **k):
			raise PermissionError("no")

		self.mods["huf.api.v1.scopes"].require_agent_allowed = deny
		with self.assertRaises(PermissionError):
			targets._run_agent(self.doc, {"input": "x"}, self.ctx)
		self.assertEqual(self.slots(), [])

	def test_existing_conversation_reused(self):
		self.run.return_value = {"agent_run_id": "R3", "success": True}
		targets._run_agent(self.doc, {"input": "x", "conversation_id": "C1"}, self.ctx)
		kw = self.run.call_args.kwargs
		self.assertEqual((kw["conversation_id"], kw["create_new"]), ("C1", False))

	def test_new_conversation_when_none(self):
		self.run.return_value = {"agent_run_id": "R3", "success": True}
		targets._run_agent(self.doc, {"input": "x"}, self.ctx)
		kw = self.run.call_args.kwargs
		self.assertEqual((kw["conversation_id"], kw["create_new"]), (None, True))


if __name__ == "__main__":
	unittest.main()
