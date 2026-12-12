"""Mutation-audit gap tests for lane L3-HYBRID (fts_query), Track-Item: AUDIT-MUT-2."""

import unittest

from huf.ai.knowledge.ranking.fts_query import build_fts_query


class TestBuildFtsQueryBoundaries(unittest.TestCase):
	def test_repeated_terms_are_deduped_case_insensitively(self):
		self.assertEqual(build_fts_query("Rewards rewards REWARDS shop"), '"Rewards" OR "shop"')

	def test_cap_is_exactly_32_distinct_terms(self):
		# Literal 32 on purpose: the existing test compares against the constant it is checking.
		words = [f"w{i}" for i in range(40)]
		self.assertEqual(build_fts_query(" ".join(words)).count(" OR ") + 1, 32)
		self.assertEqual(build_fts_query(" ".join(words[:32])).count(" OR ") + 1, 32)
		self.assertEqual(build_fts_query(" ".join(words[:31])).count(" OR ") + 1, 31)

	def test_duplicates_do_not_eat_the_cap(self):
		words = [w for i in range(32) for w in (f"w{i}", f"W{i}")]
		self.assertEqual(build_fts_query(" ".join(words)).count(" OR ") + 1, 32)
