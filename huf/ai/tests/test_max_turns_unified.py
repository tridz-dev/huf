"""Max-turns default is one helper; streaming reports exhaustion with the max-turns text."""

import re
import unittest
from pathlib import Path

from huf.ai.tests.test_run_loop_c4 import _load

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
		# both provider loops derive their round cap from the ceiling-aware helper
		self.assertEqual(len(re.findall(r'MAX_ROUNDS = effective_max_turns\(getattr\(agent, "max_turns", None\)\)', lit)), 2)

	def test_error_text_matches_detection_constant(self):
		src = (AI / "agent" / "integration.py").read_text()
		m = re.search(r"def _max_turns_error_text\(\).*?return _\((.*?)\n    \)", src, re.S)
		self.assertIsNotNone(m)
		literal = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)))
		self.assertEqual(literal, _load(20).MAX_TURNS_ERROR)


if __name__ == "__main__":
	unittest.main()
