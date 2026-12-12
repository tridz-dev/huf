"""T0: the checked-in golden JSON used by the frontend must match reasons.py exactly."""

import json
import os
import unittest

from huf.ai.knowledge.testing import export_reasons_golden as G


class TestReasonsGolden(unittest.TestCase):
	def test_golden_file_is_in_sync(self):
		self.assertTrue(os.path.exists(G.GOLDEN_PATH), "run: python -m huf.ai.knowledge.testing.export_reasons_golden")
		with open(G.GOLDEN_PATH, encoding="utf-8") as handle:
			self.assertEqual(
				handle.read(),
				G.render(),
				"reasons.golden.json drifted from reasons.py; regenerate with "
				"python -m huf.ai.knowledge.testing.export_reasons_golden",
			)

	def test_golden_is_well_formed_and_masks_raw_text(self):
		data = G.build()
		self.assertEqual(json.loads(G.render()), data)
		self.assertTrue(all(data["sentences"].values()), "every sentence group must be non-empty")
		for case in data["cases"]:
			if not case["raw"].startswith("embedding size"):  # our own sentence keeps both sizes
				self.assertNotIn(case["raw"], case["reason"])
			self.assertNotIn("10.1.2.3", case["reason"])
