"""Pure tests for the typed metadata filter contract (no bench required)."""

import sqlite3
import unittest

from huf.ai.knowledge.filters import (
	FULL_FILTERS,
	LEGACY_EQUALITY,
	NO_FILTERS,
	FilterSpec,
	InvalidFilterError,
	UnsupportedFilterError,
	check_supported,
	combine_scope,
	compile_sqlite,
)


def eq(f, v):
	return {"field": f, "op": "eq", "value": v}


class TestParse(unittest.TestCase):
	def test_empty(self):
		for raw in (None, {}, ""):
			self.assertTrue(FilterSpec.parse(raw).is_empty)

	def test_legacy_dict_is_and_of_eq(self):
		spec = FilterSpec.parse({"a": 1, "b": "x"})
		self.assertTrue(spec.is_flat_equality())
		self.assertEqual(spec.to_flat_dict(), {"a": 1, "b": "x"})
		sql, params = compile_sqlite(spec)
		self.assertEqual(params, [1, "x"])
		self.assertIn("json_extract(c.metadata, '$.a') = ?", sql)

	def test_top_level_column_uses_direct_column(self):
		sql, params = compile_sqlite({"input_id": "I1"})
		self.assertEqual(sql, "c.input_id = ?")
		self.assertEqual(params, ["I1"])

	def test_json_string(self):
		self.assertEqual(FilterSpec.parse('{"a": 1}').to_flat_dict(), {"a": 1})
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse("{not json")

	def test_unknown_operator_and_keys(self):
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse({"field": "a", "op": "regex", "value": "x"})
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse({"and": [eq("a", 1)], "or": [eq("b", 1)]})
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse({"and": []})

	def test_value_shape_validation(self):
		bad = [
			{"field": "a", "op": "in", "value": "x"},
			{"field": "a", "op": "in", "value": []},
			{"field": "a", "op": "between", "value": [1]},
			{"field": "a", "op": "between", "value": [1, None]},
			{"field": "a", "op": "gt", "value": None},
			{"field": "a", "op": "contains", "value": 3},
			{"field": "a", "op": "exists", "value": "yes"},
			{"field": "a", "op": "eq", "value": {"x": 1}},
			{"field": "a", "op": "eq"},
		]
		for raw in bad:
			with self.assertRaises(InvalidFilterError, msg=raw):
				FilterSpec.parse(raw)

	def test_bad_field_names_rejected(self):
		for name in ("a'; DROP TABLE chunks;--", "a.b", "", "a b", "$.x", None, 5):
			with self.assertRaises(InvalidFilterError, msg=name):
				FilterSpec.parse({"field": name, "op": "eq", "value": 1})
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse({"x') OR 1=1 --": 1})

	def test_depth_and_leaf_caps(self):
		node = eq("a", 1)
		for _ in range(4):
			node = {"not": node}
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse(node)
		FilterSpec.parse({"not": {"not": {"not": eq("a", 1)}}})
		many = {"and": [eq("a", i) for i in range(51)]}
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse(many)
		FilterSpec.parse({"and": [eq("a", i) for i in range(50)]})
		with self.assertRaises(InvalidFilterError):
			FilterSpec.parse({f"k{i}": i for i in range(51)})

	def test_date_coercion(self):
		import datetime
		spec = FilterSpec.parse({"field": "d", "op": "gte", "value": datetime.date(2024, 1, 2)})
		self.assertEqual(spec.root.value, "2024-01-02")


class TestCapabilities(unittest.TestCase):
	def test_default_capabilities(self):
		self.assertFalse(NO_FILTERS.supports_filters)
		check_supported(FilterSpec.parse({"a": 1}), LEGACY_EQUALITY)
		check_supported(FilterSpec.parse(None), NO_FILTERS)

	def test_unsupported_raises(self):
		with self.assertRaises(UnsupportedFilterError):
			check_supported(FilterSpec.parse({"a": 1}), NO_FILTERS, "faiss")
		with self.assertRaises(UnsupportedFilterError):
			check_supported(FilterSpec.parse({"field": "a", "op": "gt", "value": 1}), LEGACY_EQUALITY)
		with self.assertRaises(UnsupportedFilterError):
			check_supported(FilterSpec.parse({"or": [eq("a", 1), eq("b", 2)]}), LEGACY_EQUALITY)
		with self.assertRaises(UnsupportedFilterError):
			check_supported(FilterSpec.parse({"not": eq("a", 1)}), LEGACY_EQUALITY)

	def test_full_supports_everything(self):
		spec = FilterSpec.parse({"or": [{"not": eq("a", 1)}, {"field": "b", "op": "contains", "value": "x"}]})
		check_supported(spec, FULL_FILTERS)

	def test_scope_wraps_user_or(self):
		combined = combine_scope({"knowledge_source": "KS1"}, {"or": [eq("a", 1), eq("knowledge_source", "KS2")]})
		sql, params = compile_sqlite(combined)
		self.assertTrue(sql.startswith("("))
		self.assertEqual(params[0], "KS1")
		self.assertIn(" AND ", sql)

	def test_empty_scope_and_filters(self):
		self.assertTrue(combine_scope(None, None).is_empty)
		self.assertEqual(combine_scope(None, {"a": 1}).to_flat_dict(), {"a": 1})


class TestCompileExecutes(unittest.TestCase):
	"""Run the compiled SQL against a real sqlite table."""

	ROWS = [
		("1", {"year": 2022, "dept": "hr", "status": "final", "tags": "alpha beta"}),
		("2", {"year": 2024, "dept": "it", "status": "draft", "tags": "beta"}),
		("3", {"year": 2025, "dept": "it", "status": "final"}),
		("4", {"year": 2025, "dept": "ops", "status": "final", "tags": "gamma"}),
		("5", {"year": "2025", "dept": "hr"}),
	]

	def setUp(self):
		import json
		self.conn = sqlite3.connect(":memory:")
		self.conn.execute("CREATE TABLE chunks (input_id TEXT, input_type TEXT, source_title TEXT, chunk_index INT, metadata TEXT)")
		for i, m in self.ROWS:
			self.conn.execute("INSERT INTO chunks VALUES (?, 'x', 't', 0, ?)", (i, json.dumps(m)))

	def ids(self, raw):
		sql, params = compile_sqlite(raw)
		q = "SELECT c.input_id FROM chunks c" + (f" WHERE {sql}" if sql else "") + " ORDER BY 1"
		return [r[0] for r in self.conn.execute(q, params)]

	def test_operators(self):
		f = lambda op, v, field="year": {"field": field, "op": op, "value": v}  # noqa: E731
		self.assertEqual(self.ids(f("gte", 2024)), ["2", "3", "4"])
		self.assertEqual(self.ids(f("lt", 2024)), ["1"])
		self.assertEqual(self.ids(f("between", [2024, 2025])), ["2", "3", "4"])
		self.assertEqual(self.ids(f("in", ["hr", "it"], "dept")), ["1", "2", "3", "5"])
		self.assertEqual(self.ids(f("nin", ["hr", "it"], "dept")), ["4"])
		self.assertEqual(self.ids(f("ne", "draft", "status")), ["1", "3", "4", "5"])
		self.assertEqual(self.ids(f("exists", True, "tags")), ["1", "2", "4"])
		self.assertEqual(self.ids(f("exists", False, "tags")), ["3", "5"])
		self.assertEqual(self.ids(f("contains", "bet", "tags")), ["1", "2"])

	def test_boolean_logic(self):
		spec = {"and": [
			{"field": "year", "op": "gte", "value": 2024},
			{"field": "dept", "op": "in", "value": ["hr", "it"]},
			{"not": eq("status", "draft")},
		]}
		self.assertEqual(self.ids(spec), ["3"])
		self.assertEqual(self.ids({"or": [eq("dept", "ops"), eq("status", "draft")]}), ["2", "4"])
		# NOT keeps rows where the field is missing.
		self.assertEqual(self.ids({"not": eq("status", "final")}), ["2", "5"])

	def test_legacy_matches_previous_semantics(self):
		self.assertEqual(self.ids({"dept": "it", "status": "final"}), ["3"])
		self.assertEqual(self.ids({"input_id": "4"}), ["4"])
		self.assertEqual(self.ids(None), ["1", "2", "3", "4", "5"])

	def test_injection_is_bound_not_interpolated(self):
		evil = "x' OR '1'='1"
		self.assertEqual(self.ids(eq("dept", evil)), [])
		self.assertEqual(self.ids({"field": "dept", "op": "in", "value": [evil, "ops"]}), ["4"])
		self.assertEqual(self.ids({"field": "tags", "op": "contains", "value": "%"}), [])
