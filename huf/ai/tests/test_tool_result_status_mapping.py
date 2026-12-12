# Track-Item: det-edge-hunt
"""Table-driven Failed vs Completed mapping of tool results (pure, no DB/LLM)."""

import json
import random
import unittest

from huf.ai.providers import litellm as lp
from huf.ai.run_budget import tool_result_error, tool_result_pending_approval

FAILED = [
	{"success": False},
	{"success": False, "error": "x"},
	{"ok": False},
	{"ok": False, "error": {"code": "timeout", "message": "m"}},
	{"status": "error"},
	{"status": "ERROR"},
	{"status": "Failed"},
	{"error": "boom"},
	{"error": {"message": "m"}},
	{"error": ["a"]},
	{"error": {"code": "c"}, "success": True},  # structured error beats a success flag
	'{"success": false}',
	'  {"ok": false, "error": {"message": "m"}}',
	"Error executing tool foo: boom",
	"  Error executing tool foo: boom",
]
COMPLETED = [
	None, "", 0, 1, [], [{"success": False}], {}, {"success": True}, {"ok": True},
	{"ok": True, "error": "warning-like"}, {"success": True, "error": "warning-like"},
	{"status": "ok", "error": "warning-like"}, {"status": "completed", "error": "note"},
	{"status": "not_applicable", "success": False}, {"status": "not_applicable", "ok": False},
	{"error": ""}, {"error": None}, {"error": {}}, {"error": []},
	{"success": "false"}, {"success": 0}, {"ok": 0},  # only a literal False means failure
	{"errors": ["nested"]}, {"data": {"success": False}},
	"plain text", '{"success": true}', "{not json", "[1, 2]", "null", "error executing tool lowercase",
	{"ask_user": {"questions": []}, "block": "x"},
	{"approval_required": True, "success": False},
	{"type": "confirmation_request", "state": "pending", "ok": False},
	{"requires_confirmation": True, "error": "needs approval"},
	'{"approval_required": true}',
]


class TestFailedMapping(unittest.TestCase):
	def test_failed_table(self):
		for r in FAILED:
			self.assertTrue(lp._tool_result_failed(r), repr(r))

	def test_completed_table(self):
		for r in COMPLETED:
			self.assertFalse(lp._tool_result_failed(r), repr(r))

	def test_huge_results_do_not_break_or_flip(self):
		big = "x" * 2_000_000
		self.assertFalse(lp._tool_result_failed(big))
		self.assertTrue(lp._tool_result_failed(json.dumps({"success": False, "pad": big})))
		self.assertFalse(lp._tool_result_failed({"success": True, "pad": big}))

	def test_total_over_seeded_random_shapes(self):
		rng = random.Random(77)
		leaves = [None, True, False, 0, 1, "", "x", "false", [], {}, {"a": 1}, float("nan")]
		keys = ["ok", "success", "status", "error", "message", "isError", "state", "type"]
		for _ in range(1000):
			r = {rng.choice(keys): rng.choice(leaves + ["error", "ok", "failed", "pending", "confirmation_request"])
				 for _ in range(rng.randint(0, 4))}
			out = lp._tool_result_failed(r)
			self.assertIsInstance(out, bool)
			if tool_result_pending_approval(r):
				self.assertFalse(out, r)

	def test_unicode_and_nul_error_text(self):
		for t in ("\U0001f600 boom", "‮ خطأ", "nul\x00"):
			self.assertEqual(lp._tool_result_error_text({"error": t}), t)
			self.assertEqual(lp._tool_result_error_text({"error": {"message": t}}), t)

	def test_error_text_shapes_and_truncation(self):
		self.assertEqual(lp._tool_result_error_text({"error": {"code": "timeout"}}), "timeout")
		self.assertEqual(lp._tool_result_error_text({"error": {}}), "Tool call failed")
		self.assertEqual(lp._tool_result_error_text({}), "Tool call failed")
		self.assertEqual(lp._tool_result_error_text(None), "Tool call failed")
		self.assertEqual(len(lp._tool_result_error_text({"error": "e" * 10_000})), 500)
		self.assertEqual(len(lp._tool_result_error_text("p" * 10_000)), 500)
		self.assertEqual(lp._tool_result_error_text('{"error": "inner"}'), "inner")
		self.assertEqual(lp._tool_result_error_text("not json"), "not json")


class TestToolResultError(unittest.TestCase):
	def test_failure_shapes(self):
		for r in ({"success": False}, {"success": False, "error": "e"}, {"isError": True}, '{"success": false, "error": "e"}'):
			self.assertTrue(tool_result_error(r), repr(r))

	def test_non_failures_return_none(self):
		for r in (None, "", 0, [], {}, {"success": True}, "text", "{bad", {"approval_required": True, "success": False}):
			self.assertIsNone(tool_result_error(r), repr(r))

	def test_message_fallback(self):
		self.assertEqual(tool_result_error({"success": False}), "Tool reported failure.")
		self.assertEqual(tool_result_error({"success": False, "error": "E"}), "E")


if __name__ == "__main__":
	unittest.main()
