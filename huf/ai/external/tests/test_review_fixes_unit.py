# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Unit tests for the capability-gateway review fixes: approval card, output shaping,
deep-nesting guards and the ReDoS pattern check.

bench --site <site> run-tests --app huf --module huf.ai.external.tests.test_review_fixes_unit
"""

import json
import unittest
from unittest.mock import patch

from huf.ai.external import approval_card, dispatch, shaping
from huf.ai.external.published.pattern_guard import has_nested_quantifier, unsafe_patterns
from huf.ai.external.published.schema import SchemaValidationError, validate_schema


class TestApprovalCard(unittest.TestCase):
	def test_secret_keys(self):
		for key in (
			"password",
			"api_key",
			"apiKey",
			"access_token",
			"client-secret",
			"otp",
			"card_pin",
			"Authorization",
		):
			self.assertTrue(approval_card.is_secret_key(key), key)
		for key in ("order", "amount", "pincode", "spinner", "description"):
			self.assertFalse(approval_card.is_secret_key(key), key)

	def test_lines_are_readable_redacted_and_capped(self):
		lines, cut = approval_card.argument_lines(
			{
				"order": "SO-1",
				"qty": 2,
				"flags": [True, None],
				"auth": {"pwd": "x"},
				"meta": {"password": "p"},
			}
		)
		self.assertEqual(
			lines,
			[
				"order: SO-1",
				"qty: 2",
				"flags[0]: true",
				"flags[1]: null",
				"auth: [redacted]",
				"meta.password: [redacted]",
			],
		)
		self.assertFalse(cut)

	def test_value_and_total_truncation(self):
		lines, cut = approval_card.argument_lines({"big": "y" * 1000})
		self.assertTrue(cut)
		self.assertLessEqual(len(lines[0]), approval_card.MAX_VALUE_CHARS + 10)
		lines, cut = approval_card.argument_lines({f"k{i}": "v" * 150 for i in range(100)})
		self.assertTrue(cut)
		self.assertLessEqual(sum(len(x) for x in lines), approval_card.MAX_TOTAL_CHARS)
		lines, cut = approval_card.argument_lines({"items": list(range(100))})
		self.assertEqual(len(lines), approval_card.MAX_LINES)
		self.assertTrue(cut)

	def test_empty_arguments(self):
		self.assertEqual(approval_card.argument_lines({}), ([], False))


class TestShaping(unittest.TestCase):
	def test_depth_exceeds(self):
		deep = [[[[1]]]]
		self.assertTrue(shaping.depth_exceeds(deep, 3))
		self.assertFalse(shaping.depth_exceeds(deep, 4))
		self.assertFalse(shaping.depth_exceeds("x", 0))
		very = []
		for _ in range(100000):
			very = [very]
		self.assertTrue(shaping.depth_exceeds(very, 32))  # iterative: no RecursionError

	def test_project_all_depths(self):
		schema = {
			"type": "object",
			"properties": {
				"a": {"type": "object", "properties": {"b": {"type": "integer"}}},
				"free": {"type": "object", "additionalProperties": True},
				"rows": {"type": "array", "items": {"type": "object", "properties": {"id": {}}}},
			},
		}
		value = {"a": {"b": 1, "x": 2}, "free": {"k": "v"}, "rows": [{"id": 1, "z": 0}], "gone": 1}
		self.assertEqual(
			shaping.project(value, schema), {"a": {"b": 1}, "free": {"k": "v"}, "rows": [{"id": 1}]}
		)

	def test_cap_without_schema(self):
		value = {"ok": "short", "long": "x" * (shaping.MAX_FIELD_CHARS + 5)}
		node = value
		for _ in range(shaping.MAX_OUTPUT_DEPTH + 2):
			node["n"] = {}
			node = node["n"]
		capped = shaping.cap_value(value)
		self.assertEqual(capped["ok"], "short")
		self.assertEqual(len(capped["long"]), shaping.MAX_FIELD_CHARS + 1)
		self.assertIn(shaping.TOO_DEEP, json.dumps(capped))
		self.assertEqual(shaping.cap_value({"a": [1, 2]}), {"a": [1, 2]})

	def test_safe_error(self):
		self.assertIsNone(shaping.safe_error("flow", None))
		err = shaping.safe_error("procedure", "raised: Table 'tabSecret' doesn't exist", "R-1")
		self.assertEqual(err["code"], "procedure_failed")
		self.assertNotIn("tabSecret", json.dumps(err))


class TestPatternGuard(unittest.TestCase):
	def test_nested_quantifiers(self):
		for bad in ("(a+)+", r"(\w*)*", "(x+y?){2,}", "^(a|aa+)*$", "((ab)+)+"):
			self.assertTrue(has_nested_quantifier(bad), bad)
		for ok in ("^x$", "^[a-z0-9_.-]+$", "(ab)+", "(a+)?", r"^\d{3}-\d{4}$", "[(a+)]+", r"\(a+\)+"):
			self.assertFalse(has_nested_quantifier(ok), ok)

	def test_schema_with_unsafe_pattern_refused(self):
		schema = {"type": "object", "properties": {"q": {"type": "string", "pattern": "^(a+)+$"}}}
		self.assertEqual(unsafe_patterns(schema), ["^(a+)+$"])
		with self.assertRaises(SchemaValidationError):
			validate_schema(json.dumps(schema))
		with self.assertRaises(SchemaValidationError):
			validate_schema({"type": "object", "patternProperties": {"^(x*)*$": {}}})
		safe = {"type": "object", "properties": {"q": {"type": "string", "pattern": "^[a-z]+$"}}}
		self.assertEqual(validate_schema(safe), safe)


class _Req:
	def __init__(self, raw):
		self.raw = raw

	def get_data(self, cache=True):
		return self.raw

	def __bool__(self):
		return True


class TestDeepBody(unittest.TestCase):
	def test_deeply_nested_body_is_a_parse_error(self):
		raw = b"[" * 200000 + b"]" * 200000
		with (
			patch.object(dispatch, "MAX_REQUEST_BYTES", 10**6),
			patch.object(dispatch.frappe, "request", _Req(raw), create=True),
		):
			message, error = dispatch._read_body()
		self.assertIsNone(message)
		self.assertEqual(error["error"]["code"], dispatch.PARSE_ERROR)
