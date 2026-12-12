# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
"""Frappe-free unit tests for huf.ai.external.published.schema (T07-PR10).

Run: python -m pytest huf/ai/external/published/tests/test_schema.py
"""

import json
import sys
import types
import unittest

if "frappe" not in sys.modules:
	try:
		import frappe
	except ImportError:  # pragma: no cover - standalone
		sys.modules["frappe"] = types.ModuleType("frappe")

import importlib.util
import pathlib

_path = pathlib.Path(__file__).resolve().parents[1] / "schema.py"
_spec = importlib.util.spec_from_file_location("published_schema_under_test", _path)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)


class TestValidateSchema(unittest.TestCase):
	def test_empty_returns_none(self):
		for v in (None, "", "  "):
			self.assertIsNone(S.validate_schema(v))

	def test_valid_object_schema_from_string_and_dict(self):
		sch = {"type": "object", "properties": {"q": {"type": "string"}}}
		self.assertEqual(S.validate_schema(sch), sch)
		self.assertEqual(S.validate_schema(json.dumps(sch)), sch)

	def test_invalid_json(self):
		with self.assertRaises(S.SchemaValidationError):
			S.validate_schema("{nope")

	def test_not_an_object(self):
		with self.assertRaises(S.SchemaValidationError):
			S.validate_schema("[1]")

	def test_invalid_schema_keyword_type(self):
		with self.assertRaises(S.SchemaValidationError):
			S.validate_schema({"type": "object", "properties": {"a": {"type": "banana"}}})

	def test_top_level_must_be_object(self):
		with self.assertRaises(S.SchemaValidationError):
			S.validate_schema({"type": "string"})
		self.assertEqual(S.validate_schema({"type": "string"}, require_object=False), {"type": "string"})

	def test_remote_ref_refused_local_ref_allowed(self):
		with self.assertRaises(S.SchemaValidationError):
			S.validate_schema({"type": "object", "properties": {"a": {"$ref": "http://evil/x.json"}}})
		S.validate_schema(
			{"type": "object", "$defs": {"a": {"type": "string"}}, "properties": {"a": {"$ref": "#/$defs/a"}}}
		)

	def test_oversize(self):
		big = {
			"type": "object",
			"properties": {f"p{i}": {"type": "string", "description": "x" * 50} for i in range(2000)},
		}
		with self.assertRaises(S.SchemaValidationError):
			S.validate_schema(big)


class TestVersion(unittest.TestCase):
	def test_stable_and_sensitive(self):
		a = S.compute_schema_version({"a": 1, "b": 2}, None)
		self.assertEqual(a, S.compute_schema_version({"b": 2, "a": 1}, None))
		self.assertNotEqual(a, S.compute_schema_version({"a": 1, "b": 3}, None))
		self.assertNotEqual(a, S.compute_schema_version({"a": 1, "b": 2}, {"type": "object"}))


class TestDerive(unittest.TestCase):
	def test_agent(self):
		sch = S.derive_agent_input()
		self.assertEqual(sch["required"], ["input"])
		self.assertIn("conversation_id", sch["properties"])
		S.validate_schema(sch)

	def test_procedure_uses_contract_or_open_object(self):
		sch = {"type": "object", "properties": {"q": {"type": "string"}}}
		self.assertEqual(S.derive_procedure_input(json.dumps(sch)), sch)
		self.assertEqual(S.derive_procedure_input(None)["additionalProperties"], True)
		self.assertEqual(S.derive_procedure_input("garbage")["type"], "object")

	def test_flow_fields(self):
		d = {
			"nodes": [
				{"type": "output"},
				{
					"type": "trigger.manual",
					"config": {
						"fields": [
							{"name": "email", "type": "string", "required": True},
							{"name": "n", "type": "int"},
							{"type": "x"},
						]
					},
				},
			]
		}
		sch = S.derive_flow_input(d)
		self.assertEqual(sch["properties"]["n"]["type"], "integer")
		self.assertEqual(sch["required"], ["email"])
		self.assertFalse(sch["additionalProperties"])

	def test_flow_explicit_schema_and_fallbacks(self):
		explicit = {"type": "object", "properties": {"z": {"type": "string"}}}
		d = json.dumps({"nodes": [{"type": "trigger.webhook", "config": {"input_schema": explicit}}]})
		self.assertEqual(S.derive_flow_input(d), explicit)
		for bad in (None, "x", {}, {"nodes": []}, {"nodes": [{"type": "trigger.manual"}]}):
			self.assertEqual(S.derive_flow_input(bad)["additionalProperties"], True)

	def test_flow_contract_schema_preferred_over_fields(self):
		contract = {"type": "object", "properties": {"c": {"type": "string"}}}
		d = {
			"contract": {"input_schema": contract},
			"nodes": [{"type": "trigger.manual", "config": {"fields": [{"name": "f"}]}}],
		}
		self.assertEqual(S.derive_flow_input(d), contract)
		d["contract"]["input_schema"] = {"type": "object"}  # no properties: falls through to fields
		self.assertIn("f", S.derive_flow_input(d)["properties"])

	def test_flow_invalid_explicit_falls_back(self):
		d = {"nodes": [{"type": "trigger.manual", "config": {"input_schema": {"type": "banana"}}}]}
		self.assertEqual(S.derive_flow_input(d)["properties"], {})

	def test_derive_unknown_target(self):
		with self.assertRaises(S.SchemaValidationError):
			S.derive_input_schema("Bogus", "x")


if __name__ == "__main__":
	unittest.main()
