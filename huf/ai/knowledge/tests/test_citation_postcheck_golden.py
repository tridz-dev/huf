"""Golden cases shared with the TypeScript mirror (frontend/src/lib/knowledge/normalizeAnswer.test.ts)."""

import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, ROOT)

from huf.ai.knowledge.citations.postcheck import normalize_answer

FIXTURE = os.path.join(ROOT, "frontend", "src", "test-fixtures", "citation-postcheck-golden.json")


class TestPostcheckGolden(unittest.TestCase):
	def test_every_golden_case(self):
		with open(FIXTURE, encoding="utf-8") as fh:
			cases = json.load(fh)["cases"]
		self.assertGreaterEqual(len(cases), 20)
		for case in cases:
			with self.subTest(case["id"]):
				cits = [{"n": i, "title": t} for i, t in enumerate(case["titles"], 1)]
				got = normalize_answer(case["answer"], cits)
				want = dict(case["expect"])
				want["mapped"] = {int(k): v for k, v in want["mapped"].items()}
				self.assertEqual(got, want)
