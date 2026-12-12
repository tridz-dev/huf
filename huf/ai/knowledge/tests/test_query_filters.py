"""Pure tests for validated AI metadata filter inference (no bench needed)."""

import unittest

from huf.ai.knowledge.metadata_schema import normalize_schema
from huf.ai.knowledge.retrieval.query_filters import (
	MAX_CLAUSES,
	build_response_schema,
	infer_filters,
	sanitize_clauses,
)


def _schema():
	return normalize_schema(
		[
			{"fieldname": "year", "type": "number"},
			{"fieldname": "dept", "type": "enum", "allowed_values": "hr\nit"},
			{"fieldname": "author", "type": "string"},
		]
	)


def _fake(payload):
	calls = []

	def extractor(schema, request):
		calls.append(request)
		return payload

	extractor.calls = calls
	return extractor


def _infer(payload, query="What did HR publish in 2024?", **kw):
	extractor = _fake(payload)
	result = infer_filters(query, _schema(), provider="p", model="m", extractor=extractor, **kw)
	return result, extractor


class TestResponseSchema(unittest.TestCase):
	def test_restricts_fields_and_operators_to_schema(self):
		schema = build_response_schema(_schema())
		clause = schema["properties"]["filters"]["items"]
		self.assertEqual(clause["properties"]["field"]["enum"], ["year", "dept", "author"])
		self.assertIn("between", clause["properties"]["op"]["enum"])
		self.assertFalse(schema["additionalProperties"])


class TestSanitizeClauses(unittest.TestCase):
	def test_valid_clause_is_kept_and_coerced(self):
		clauses, dropped = sanitize_clauses([{"field": "year", "op": "eq", "value": "2024"}], _schema())
		self.assertEqual(clauses, [{"field": "year", "op": "eq", "value": 2024}])
		self.assertEqual(dropped, [])

	def test_unknown_field_is_dropped(self):
		clauses, dropped = sanitize_clauses([{"field": "secret", "op": "eq", "value": "x"}], _schema())
		self.assertEqual(clauses, [])
		self.assertEqual(dropped[0]["reason"], "unknown_field")

	def test_operator_not_allowed_for_field_is_dropped(self):
		schema = normalize_schema([{"fieldname": "author", "type": "string", "operators": ["eq"]}])
		clauses, dropped = sanitize_clauses([{"field": "author", "op": "gt", "value": "a"}], schema)
		self.assertEqual(clauses, [])
		self.assertEqual(dropped[0]["reason"], "bad_operator")

	def test_hallucinated_enum_value_is_dropped(self):
		clauses, dropped = sanitize_clauses([{"field": "dept", "op": "eq", "value": "finance"}], _schema())
		self.assertEqual(clauses, [])
		self.assertEqual(dropped[0]["reason"], "bad_value")

	def test_wrong_type_value_is_dropped(self):
		clauses, dropped = sanitize_clauses([{"field": "year", "op": "eq", "value": "last year"}], _schema())
		self.assertEqual(clauses, [])
		self.assertEqual(dropped[0]["reason"], "bad_value")

	def test_bool_is_not_a_number(self):
		clauses, _ = sanitize_clauses([{"field": "year", "op": "eq", "value": True}], _schema())
		self.assertEqual(clauses, [])

	def test_list_operator_needs_non_empty_list(self):
		clauses, dropped = sanitize_clauses([{"field": "dept", "op": "in", "value": []}], _schema())
		self.assertEqual(clauses, [])
		self.assertEqual(dropped[0]["reason"], "bad_value")
		clauses, _ = sanitize_clauses([{"field": "dept", "op": "in", "value": ["hr", "it"]}], _schema())
		self.assertEqual(clauses[0]["value"], ["hr", "it"])

	def test_between_needs_two_bounds(self):
		clauses, dropped = sanitize_clauses([{"field": "year", "op": "between", "value": [2020]}], _schema())
		self.assertEqual(clauses, [])
		self.assertEqual(dropped[0]["reason"], "bad_value")

	def test_malformed_items_are_dropped_not_raised(self):
		raw = ["oops", {"field": None, "op": None}, {"field": "year", "op": "eq", "value": 1}]
		clauses, dropped = sanitize_clauses(raw, _schema())
		self.assertEqual(len(clauses), 1)
		self.assertEqual(len(dropped), 2)

	def test_non_list_is_rejected(self):
		clauses, dropped = sanitize_clauses({"field": "year"}, _schema())
		self.assertEqual(clauses, [])
		self.assertEqual(dropped[0]["reason"], "not_a_list")

	def test_none_means_no_clauses_and_no_drops(self):
		self.assertEqual(sanitize_clauses(None, _schema()), ([], []))

	def test_clause_count_is_capped(self):
		raw = [{"field": "year", "op": "eq", "value": i} for i in range(MAX_CLAUSES + 5)]
		clauses, _ = sanitize_clauses(raw, _schema())
		self.assertEqual(len(clauses), MAX_CLAUSES)


class TestInferFilters(unittest.TestCase):
	def test_no_schema_means_no_model_call(self):
		extractor = _fake({"filters": [], "confidence": 1})
		result = infer_filters("anything", [], provider="p", model="m", extractor=extractor)
		self.assertTrue(result.is_empty)
		self.assertEqual(extractor.calls, [])

	def test_blank_query_means_no_model_call(self):
		result, extractor = _infer({"filters": [], "confidence": 1}, query="   ")
		self.assertTrue(result.is_empty)
		self.assertEqual(extractor.calls, [])

	def test_single_valid_clause_becomes_spec(self):
		result, extractor = _infer(
			{"filters": [{"field": "dept", "op": "eq", "value": "hr"}], "confidence": 0.9}
		)
		self.assertEqual(result.spec, {"field": "dept", "op": "eq", "value": "hr"})
		self.assertAlmostEqual(result.confidence, 0.9)
		self.assertEqual(len(extractor.calls), 1)

	def test_multiple_clauses_are_and_grouped(self):
		result, _ = _infer(
			{
				"filters": [
					{"field": "dept", "op": "eq", "value": "hr"},
					{"field": "year", "op": "eq", "value": 2024},
				],
				"confidence": 0.8,
			}
		)
		self.assertEqual(len(result.spec["and"]), 2)

	def test_low_confidence_yields_no_filter(self):
		result, _ = _infer({"filters": [{"field": "dept", "op": "eq", "value": "hr"}], "confidence": 0.2})
		self.assertTrue(result.is_empty)

	def test_all_clauses_invalid_yields_no_filter_but_records_drops(self):
		result, _ = _infer({"filters": [{"field": "dept", "op": "eq", "value": "legal"}], "confidence": 1})
		self.assertTrue(result.is_empty)
		self.assertEqual(result.dropped[0]["reason"], "bad_value")

	def test_non_object_output_is_treated_as_empty(self):
		result, _ = _infer(["not", "an", "object"])
		self.assertTrue(result.is_empty)

	def test_bad_confidence_is_clamped_to_zero(self):
		for raw in ("high", None, float("nan"), True):
			result, _ = _infer({"filters": [{"field": "dept", "op": "eq", "value": "hr"}], "confidence": raw})
			self.assertTrue(result.is_empty, raw)
			self.assertEqual(result.confidence, 0.0)

	def test_confidence_above_one_is_clamped(self):
		result, _ = _infer({"filters": [{"field": "dept", "op": "eq", "value": "hr"}], "confidence": 7})
		self.assertEqual(result.confidence, 1.0)
		self.assertIsNotNone(result.spec)

	def test_custom_threshold_is_respected(self):
		payload = {"filters": [{"field": "dept", "op": "eq", "value": "hr"}], "confidence": 0.6}
		self.assertTrue(_infer(payload, min_confidence=0.9)[0].is_empty)
		self.assertFalse(_infer(payload, min_confidence=0.5)[0].is_empty)

	def test_request_carries_query_and_schema_limited_response(self):
		_, extractor = _infer({"filters": [], "confidence": 0})
		request = extractor.calls[0]
		self.assertEqual(request["messages"][-1], {"role": "user", "content": "What did HR publish in 2024?"})
		self.assertIn("dept", request["messages"][0]["content"])
		self.assertIn("filters", request["response_schema"]["properties"])


if __name__ == "__main__":
	unittest.main()
