# Track-Item: C4-run-loop
"""Stubbed tests: max_turns ceiling and tool_result failure detection."""

import importlib.util
import os
import sys
import unittest
from unittest.mock import MagicMock

PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "run_budget.py")


def _load(ceiling):
	fr = MagicMock()
	fr.db.get_single_value.return_value = ceiling
	utils = MagicMock()
	utils.cint = lambda v, d=0: int(v) if v not in (None, "") else d
	saved = {k: sys.modules.get(k) for k in ("frappe", "frappe.utils", "huf", "huf.ai", "huf.ai.cost_calculator")}
	sys.modules.update({"frappe": fr, "frappe.utils": utils, "huf": MagicMock(), "huf.ai": MagicMock(), "huf.ai.cost_calculator": MagicMock()})
	try:
		spec = importlib.util.spec_from_file_location("rb_c4", PATH)
		mod = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(mod)
	finally:
		for k, v in saved.items():
			if v is None:
				sys.modules.pop(k, None)
			else:
				sys.modules[k] = v
	return mod


class TestC4(unittest.TestCase):
	def test_ceiling_caps_agent_turns(self):
		self.assertEqual(_load(1).effective_max_turns(20), 1)
		self.assertEqual(_load(20).effective_max_turns(5), 5)
		self.assertEqual(_load(0).effective_max_turns(30), 20)

	def test_tool_result_errors(self):
		m = _load(20)
		self.assertIsNone(m.tool_result_error({"success": True}))
		self.assertIsNone(m.tool_result_error("text"))
		self.assertIsNotNone(m.tool_result_error({"ok": False, "status": "Failed"}))
		self.assertIsNotNone(m.tool_result_error({"ok": False, "status": "ERROR"}))
		self.assertEqual(m.tool_result_error({"success": False, "error": "boom"}), "boom")
		self.assertTrue(m.tool_result_error({"isError": True}))
		self.assertIsNone(m.tool_result_error({"approval_required": True}))
		self.assertTrue(m.tool_result_pending_approval({"status": "approval_required"}))
		gate = '{"type":"confirmation_request","id":"ATC-1","state":"pending","requires_confirmation":true,"denied":true}'
		self.assertTrue(m.tool_result_pending_approval(gate))
		self.assertTrue(m.tool_result_pending_approval(__import__("json").loads(gate)))
		self.assertIsNone(m.tool_result_error(gate))
		self.assertFalse(m.tool_result_pending_approval('{"type":"confirmation_request","state":"executed"}'))
		self.assertFalse(m.tool_result_pending_approval("plain text"))

	def test_bound_procedure_envelope_failure(self):
		m = _load(20)
		failed = '{"ok": false, "status": "failed", "run": "AGPR-1", "error": "step lookup failed"}'
		self.assertEqual(m.tool_result_error(failed), "step lookup failed")
		self.assertTrue(m.tool_result_error({"ok": False, "status": "failed"}))
		self.assertIsNone(m.tool_result_error('{"ok": true, "status": "completed", "error": null}'))
		self.assertIsNone(m.tool_result_error({"ok": False}))
		self.assertIsNone(m.tool_result_error("{not json"))

	def test_not_applicable_is_not_an_error(self):
		m = _load(20)
		self.assertIsNone(m.tool_result_error('{"ok": false, "status": "not_applicable", "error": null}'))
		self.assertIsNone(m.tool_result_error({"ok": False, "status": "not_applicable"}))

	def test_plain_string_tool_json_failures(self):
		m = _load(20)
		self.assertEqual(m.tool_result_error('{"success": false, "error": "nope"}'), "nope")
		self.assertTrue(m.tool_result_error('{"isError": true}'))
		# HTTP-style payloads without a procedure status are not failures
		self.assertIsNone(m.tool_result_error('{"ok": false, "code": 404}'))
