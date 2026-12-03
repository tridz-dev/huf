"""A generated eval case id must satisfy the dataset's own slug rule, whatever the agent or flow is called."""

import unittest

from huf.ai.evals.dataset_io import CASE_ID_RE
from huf.ai.tools.hub.solution_assets import make_case


class TestCaseIdSlug(unittest.TestCase):
	def _id(self, slug, index=1):
		return make_case(slug, index, "prompt", "criteria", "tag", {"source": "test"})["case_id"]

	def test_plain_name_unchanged(self):
		self.assertEqual(self._id("support-agent", 3), "support-agent-03")

	def test_leading_underscore_is_stripped(self):
		cid = self._id("_TestAgent")  # agent/test_records.json names the fixture agent this way
		self.assertEqual(cid, "TestAgent-01")
		self.assertRegex(cid, CASE_ID_RE.pattern)

	def test_leading_dots_and_dashes_are_stripped(self):
		for slug in ("..hidden", "-x", "_.-y"):
			self.assertRegex(self._id(slug), CASE_ID_RE.pattern)

	def test_empty_or_symbol_only_slug_gets_a_fallback(self):
		for slug in ("", "___", None):
			cid = self._id(slug)
			self.assertRegex(cid, CASE_ID_RE.pattern)
			self.assertTrue(cid.startswith("case-"))

	def test_long_slug_is_capped_and_still_valid(self):
		cid = self._id("_" + "a" * 300)
		self.assertLessEqual(len(cid), 128)
		self.assertRegex(cid, CASE_ID_RE.pattern)
