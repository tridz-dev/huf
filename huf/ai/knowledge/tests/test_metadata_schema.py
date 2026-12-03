"""Pure tests for the typed metadata schema (no bench needed)."""

import unittest

from huf.ai.knowledge.filters import FilterSpec
from huf.ai.knowledge.metadata_schema import (
	MetadataSchemaError,
	describe_schema_text,
	normalize_field,
	normalize_schema,
	validate_filter,
	validate_metadata,
)


def _schema():
	return normalize_schema(
		[
			{"fieldname": "year", "type": "number"},
			{"fieldname": "dept", "type": "enum", "allowed_values": "hr\nit"},
			{"fieldname": "published", "type": "date", "operators": "gte, lte"},
			{"fieldname": "draft", "type": "boolean"},
			{"fieldname": "author", "type": "string", "required": 1, "description": "Writer"},
		]
	)


class TestSchemaDefinition(unittest.TestCase):
	def test_defaults_per_type(self):
		f = normalize_field({"fieldname": "year", "type": "number"})
		self.assertIn("between", f["operators"])
		self.assertNotIn("contains", f["operators"])
		self.assertEqual(normalize_field({"fieldname": "a"})["type"], "string")

	def test_reserved_and_invalid_names(self):
		for name in ("input_id", "Page", "chunk_index", "source_title", "1bad", "has space", ""):
			with self.assertRaises(MetadataSchemaError, msg=name):
				normalize_field({"fieldname": name})

	def test_enum_rules(self):
		with self.assertRaises(MetadataSchemaError):
			normalize_field({"fieldname": "d", "type": "enum"})
		with self.assertRaises(MetadataSchemaError):
			normalize_field({"fieldname": "d", "type": "string", "allowed_values": "a"})

	def test_bad_operator_for_type(self):
		with self.assertRaises(MetadataSchemaError):
			normalize_field({"fieldname": "d", "type": "boolean", "operators": "gt"})

	def test_duplicates_case_insensitive(self):
		with self.assertRaises(MetadataSchemaError):
			normalize_schema([{"fieldname": "a"}, {"fieldname": "A"}])


class TestValidateMetadata(unittest.TestCase):
	def test_coercion(self):
		out = validate_metadata(
			{"year": "2024", "draft": "yes", "dept": "hr", "published": "2024-05-01", "author": " x "},
			_schema(),
		)
		self.assertEqual(out, {"year": 2024, "draft": True, "dept": "hr", "published": "2024-05-01", "author": "x"})

	def test_float_kept(self):
		self.assertEqual(validate_metadata({"year": 1.5}, _schema())["year"], 1.5)

	def test_bad_values(self):
		for bad in ({"year": "abc"}, {"year": True}, {"year": float("nan")}, {"draft": "maybe"},
			{"dept": "legal"}, {"published": "yesterday"}, {"author": ["a"]}):
			with self.assertRaises(MetadataSchemaError, msg=str(bad)):
				validate_metadata(bad, _schema())

	def test_reserved_keys_rejected_with_and_without_schema(self):
		for schema in (None, _schema()):
			with self.assertRaises(MetadataSchemaError):
				validate_metadata({"input_id": "x"}, schema)
			with self.assertRaises(MetadataSchemaError):
				validate_metadata({"PAGE": 3}, schema)

	def test_unknown_key_only_rejected_when_enforced(self):
		self.assertEqual(validate_metadata({"extra": "v"}, _schema())["extra"], "v")
		with self.assertRaises(MetadataSchemaError):
			validate_metadata({"extra": "v"}, _schema(), enforce=True)

	def test_required_only_when_enforced(self):
		validate_metadata({"year": 1}, _schema())
		with self.assertRaises(MetadataSchemaError):
			validate_metadata({"year": 1}, _schema(), enforce=True)

	def test_json_string_and_bad_shapes(self):
		self.assertEqual(validate_metadata('{"a": 1}', None), {"a": 1})
		self.assertEqual(validate_metadata("", None), {})
		for bad in ("[1]", "{oops", 5):
			with self.assertRaises(MetadataSchemaError):
				validate_metadata(bad, None)

	def test_unsafe_key_and_size(self):
		with self.assertRaises(MetadataSchemaError):
			validate_metadata({"a-b": 1}, None)
		with self.assertRaises(MetadataSchemaError):
			validate_metadata({"big": "x" * 9000}, None)


class TestValidateFilter(unittest.TestCase):
	def check(self, raw):
		validate_filter(FilterSpec.parse(raw), _schema())

	def test_valid_typed_filters(self):
		self.check({"and": [{"field": "year", "op": "gte", "value": 2024},
			{"field": "dept", "op": "in", "value": ["hr", "it"]},
			{"not": {"field": "draft", "op": "eq", "value": True}}]})
		self.check({"field": "year", "op": "between", "value": [2020, 2024]})
		self.check({"author": "bob"})
		self.check({"field": "input_id", "op": "eq", "value": "x"})

	def test_unknown_field(self):
		with self.assertRaisesRegex(MetadataSchemaError, "Unknown filter field 'nope'"):
			self.check({"nope": 1})

	def test_bad_operator(self):
		with self.assertRaisesRegex(MetadataSchemaError, "not allowed on 'published'"):
			self.check({"field": "published", "op": "eq", "value": "2024-01-01"})
		with self.assertRaises(MetadataSchemaError):
			self.check({"field": "year", "op": "contains", "value": "2"})

	def test_bad_value_types(self):
		with self.assertRaises(MetadataSchemaError):
			self.check({"field": "year", "op": "gt", "value": "abc"})
		with self.assertRaises(MetadataSchemaError):
			self.check({"field": "dept", "op": "eq", "value": "legal"})

	def test_no_schema_is_noop(self):
		validate_filter(FilterSpec.parse({"anything": 1}), [])


class TestDescribe(unittest.TestCase):
	def test_text(self):
		text = describe_schema_text(_schema(), {"author": ["bob"]})
		self.assertIn("year (number)", text)
		self.assertIn("Values: hr, it", text)
		self.assertIn("Example values: bob", text)
		self.assertIn("Writer", text)
