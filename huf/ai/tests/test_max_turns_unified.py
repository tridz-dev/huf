"""Max-turns default is one helper; streaming reports exhaustion with the max-turns text."""

import re
import unittest
from pathlib import Path

import importlib.util, sys

_spec = importlib.util.spec_from_file_location("c4_helper", Path(__file__).with_name("test_run_loop_c4.py"))
_c4 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_c4)
_load = _c4._load

AI = Path(__file__).resolve().parent.parent


class TestMaxTurnsUnified(unittest.TestCase):
	def test_default_and_ceiling_share_one_value(self):
		m = _load(0)
		self.assertEqual(m.DEFAULT_MAX_TURNS, 20)
		self.assertEqual(m.effective_max_turns(0), 20)
		self.assertEqual(m.effective_max_turns(None), 20)
		self.assertEqual(m.max_turns_ceiling(), 20)
		self.assertEqual(_load(7).max_turns_ceiling(), 7)
		self.assertEqual(_load(7).effective_max_turns(0), 7)
		self.assertEqual(_load(50).effective_max_turns(3), 3)

	def test_no_stray_defaults(self):
		rb = (AI / "run_budget.py").read_text()
		self.assertNotIn("or 10,", rb)
		self.assertNotIn("max_turns_ceiling=10", rb)
		lit = (AI / "providers" / "litellm.py").read_text()
		self.assertNotRegex(lit, r'"max_turns", 10\)')
		self.assertEqual(len(re.findall(r"getattr\(agent, \"max_turns\", None\) or DEFAULT_MAX_TURNS", lit)), 2)

	def test_stream_reports_max_turns_error(self):
		lit = (AI / "providers" / "litellm.py").read_text()
		i = lit.index("if last_round_used_tools:")
		block = lit[i : i + 400]
		self.assertIn("MAX_TURNS_ERROR", block)
		self.assertIn('"error_kind": "max_turns"', block)
		self.assertLess(block.index("MAX_TURNS_ERROR"), 400)
		# the max-turns check must come before the empty-response error
		self.assertLess(i, lit.index("_empty_response_message(normalized_model)", i - 200))


if __name__ == "__main__":
	unittest.main()
