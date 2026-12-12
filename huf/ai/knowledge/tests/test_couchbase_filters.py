"""Tests for the Couchbase filter translation and client-side verification (no Couchbase needed).

Run with: bench --site <site> run-tests --module huf.ai.knowledge.tests.test_couchbase_filters
"""

import unittest

from huf.ai.knowledge.backends.couchbase_backend import filters as cf
from huf.ai.knowledge.filters import FilterSpec, UnsupportedFilterError, check_supported

SCOPE = [("site_name", "a.localhost"), ("knowledge_source", "src")]


def compile_(raw):
	return cf.compile_query(FilterSpec.parse(raw).root, SCOPE)


def leaf(field, op, value):
	return {"field": field, "op": op, "value": value}


class TestCompile(unittest.TestCase):
	def test_scope_only(self):
		q = compile_(None)
		self.assertEqual(
			q,
			{
				"conjuncts": [
					{"term": "a.localhost", "field": "metadata.site_name"},
					{"term": "src", "field": "metadata.knowledge_source"},
				]
			},
		)

	def test_eq_types(self):
		self.assertIn({"term": "x", "field": "metadata.a"}, compile_(leaf("a", "eq", "x"))["conjuncts"])
		self.assertIn({"bool": True, "field": "metadata.a"}, compile_(leaf("a", "eq", True))["conjuncts"])
		num = {"min": 3, "max": 3, "inclusive_min": True, "inclusive_max": True, "field": "metadata.a"}
		self.assertIn(num, compile_(leaf("a", "eq", 3))["conjuncts"])

	def test_ne_in_nin(self):
		eq = {"term": "x", "field": "metadata.a"}
		self.assertIn({"must_not": {"disjuncts": [eq]}}, compile_(leaf("a", "ne", "x"))["conjuncts"])
		self.assertIn({"disjuncts": [eq]}, compile_(leaf("a", "in", ["x"]))["conjuncts"])
		got = compile_(leaf("a", "nin", ["x", "y"]))["conjuncts"][-1]
		self.assertEqual(len(got["must_not"]["disjuncts"]), 2)

	def test_ranges_and_between(self):
		got = compile_(leaf("year", "gte", 2024))["conjuncts"][-1]
		self.assertEqual(got, {"min": 2024, "inclusive_min": True, "field": "metadata.year"})
		got = compile_(leaf("year", "lt", 2030))["conjuncts"][-1]
		self.assertEqual(got, {"max": 2030, "inclusive_max": False, "field": "metadata.year"})
		got = compile_(leaf("year", "between", [1, 5]))["conjuncts"][-1]
		self.assertEqual(len(got["conjuncts"]), 2)

	def test_text_range_refused(self):
		with self.assertRaises(UnsupportedFilterError):
			compile_(leaf("d", "gt", "2024-01-01"))

	def test_or_stays_nested_under_scope(self):
		q = compile_({"or": [leaf("a", "eq", "x"), leaf("b", "eq", "y")]})
		self.assertEqual(len(q["conjuncts"]), 3)
		self.assertEqual(len(q["conjuncts"][-1]["disjuncts"]), 2)
		self.assertEqual(q["conjuncts"][0]["field"], "metadata.site_name")

	def test_not_group(self):
		q = compile_({"not": leaf("a", "eq", "x")})
		self.assertEqual(q["conjuncts"][-1], {"must_not": {"disjuncts": [{"term": "x", "field": "metadata.a"}]}})


class TestCapabilities(unittest.TestCase):
	def check(self, raw):
		check_supported(FilterSpec.parse(raw), cf.CAPABILITIES, "CouchbaseBackend")

	def test_supported(self):
		self.check({"and": [leaf("a", "in", ["x"]), {"or": [leaf("n", "gt", 1), leaf("n", "lt", 0)]}]})
		self.check({"not": leaf("a", "eq", "x")})

	def test_exists_and_contains_fail_clearly(self):
		for op, value in (("exists", True), ("contains", "x")):
			with self.assertRaises(UnsupportedFilterError):
				self.check(leaf("a", op, value))


class TestMatches(unittest.TestCase):
	def m(self, raw, meta):
		return cf.matches(FilterSpec.parse(raw).root, meta)

	def test_none_matches(self):
		self.assertTrue(cf.matches(None, {}))

	def test_eq_is_type_strict(self):
		self.assertTrue(self.m(leaf("a", "eq", "x"), {"a": "x"}))
		self.assertFalse(self.m(leaf("a", "eq", 1), {"a": "1"}))
		self.assertFalse(self.m(leaf("a", "eq", 1), {"a": True}))
		self.assertFalse(self.m(leaf("a", "eq", "x"), {}))

	def test_ne_nin_match_missing_field(self):
		self.assertTrue(self.m(leaf("a", "ne", "x"), {}))
		self.assertFalse(self.m(leaf("a", "ne", "x"), {"a": "x"}))
		self.assertTrue(self.m(leaf("a", "nin", ["x"]), {"a": "y"}))

	def test_in_and_ranges(self):
		self.assertTrue(self.m(leaf("a", "in", ["x", "y"]), {"a": "y"}))
		self.assertTrue(self.m(leaf("n", "between", [1, 3]), {"n": 3}))
		self.assertFalse(self.m(leaf("n", "gt", 3), {"n": 3}))
		self.assertFalse(self.m(leaf("n", "gt", 3), {"n": "9"}))

	def test_groups(self):
		spec = {"and": [leaf("a", "eq", "x"), {"or": [leaf("n", "lt", 2), leaf("b", "eq", "z")]}]}
		self.assertTrue(self.m(spec, {"a": "x", "b": "z", "n": 9}))
		self.assertFalse(self.m(spec, {"a": "x", "b": "q", "n": 9}))
		self.assertTrue(self.m({"not": leaf("a", "eq", "x")}, {"a": "y"}))
