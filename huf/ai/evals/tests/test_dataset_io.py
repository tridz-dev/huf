"""Unit tests (no bench needed) for huf.ai.evals.dataset_io pure helpers."""
import json
import unittest

from huf.ai.evals import dataset_io as io


def case(**kw):
	base = {"case_id": "c1", "input_prompt": "hello"}
	base.update(kw)
	return base


class TestValidation(unittest.TestCase):
	def test_valid_minimal(self):
		self.assertEqual(io.validate_case_dict(case()), [])

	def test_required_and_slug(self):
		self.assertTrue(io.validate_case_dict({"input_prompt": "x"}))
		self.assertTrue(io.validate_case_dict(case(case_id="bad id!")))
		self.assertTrue(io.validate_case_dict(case(input_prompt=" ")))

	def test_bad_json_and_shapes(self):
		self.assertTrue(io.validate_case_dict(case(input_context_json="{nope")))
		self.assertTrue(io.validate_case_dict(case(input_context_json="[1]")))
		self.assertTrue(io.validate_case_dict(case(expected_tool_calls_json='[{"args_match":{}}]')))
		self.assertTrue(io.validate_case_dict(case(expected_tool_calls_json='{"tool":"a"}')))
		self.assertTrue(io.validate_case_dict(case(forbidden_tool_calls_json="[1]")))
		self.assertTrue(io.validate_case_dict(case(expected_knowledge_json="[]")))

	def test_good_json(self):
		row = case(
			input_context_json={"messages": [], "variables": {"a": 1}},
			expected_tool_calls_json=[{"tool": "t", "args_match": {"a": 1}}],
			forbidden_tool_calls_json=["x", {"tool": "y"}],
			expected_knowledge_json={"must_not_return": ["d"]},
		)
		self.assertEqual(io.validate_case_dict(row), [])

	def test_numbers_and_origin(self):
		self.assertTrue(io.validate_case_dict(case(max_latency_ms="abc")))
		self.assertTrue(io.validate_case_dict(case(max_cost_usd="-1")))
		self.assertTrue(io.validate_case_dict(case(origin="Nope")))
		self.assertTrue(io.validate_case_dict(case(max_cost_usd="nan")))
		self.assertTrue(io.validate_case_dict(case(max_cost_usd="inf")))
		self.assertEqual(io.validate_case_dict(case(max_latency_ms="100", max_cost_usd="0.5")), [])


class TestEscaping(unittest.TestCase):
	def test_escape_roundtrip(self):
		for text in ["=1+1", "+x", "-x", "@sum", "'=x", "''@y", "plain", "'quoted", "", "\tTab"]:
			self.assertEqual(io.unescape_cell(io.escape_cell(text)), text, text)

	def test_escape_prefix(self):
		self.assertEqual(io.escape_cell("=cmd"), "'=cmd")
		self.assertEqual(io.escape_cell("plain"), "plain")
		self.assertEqual(io.escape_cell(None), "")


class TestParseDump(unittest.TestCase):
	def test_csv_roundtrip_semantic(self):
		rows = [
			case(case_id="a", input_prompt="=SUM(A1)", rubric="-bad", tags="x,y",
				expected_tool_calls_json='[{"tool":"t"}]', enabled=1),
			case(case_id="b", input_prompt='multi\nline, "quoted"'),
		]
		text = io.serialize_rows([io.normalize_case(r) for r in rows], "csv")
		self.assertIn("'=SUM(A1)", text)
		back = [io.normalize_case(r) for r in io.parse_rows(text, "csv")]
		self.assertEqual(back, [io.normalize_case(r) for r in rows])

	def test_json_roundtrip(self):
		rows = [io.normalize_case(case(expected_knowledge_json={"k": [1]}))]
		text = io.serialize_rows(rows, "json")
		self.assertEqual(json.loads(text)["cases"][0]["expected_knowledge_json"], {"k": [1]})
		self.assertEqual([io.normalize_case(r) for r in io.parse_rows(text, "json")], rows)

	def test_normalize_is_deterministic(self):
		a = io.normalize_case(case(input_context_json='{"b":1, "a":2}'))
		b = io.normalize_case(case(input_context_json={"a": 2, "b": 1}))
		self.assertEqual(a, b)

	def test_limits_and_errors(self):
		with self.assertRaises(ValueError):
			io.parse_rows("x", "xml")
		with self.assertRaises(ValueError):
			io.parse_rows("case_id,bogus\na,b\n", "csv")
		with self.assertRaises(ValueError):
			io.parse_rows("[1]", "json")
		with self.assertRaises(ValueError):
			io.parse_rows(b"x" * (io.MAX_BYTES + 1), "csv")
		many = json.dumps([case(case_id=f"c{i}") for i in range(io.MAX_ROWS + 1)])
		with self.assertRaises(ValueError):
			io.parse_rows(many, "json")

	def test_bom_csv(self):
		rows = io.parse_rows("﻿case_id,input_prompt\na,b\n", "csv")
		self.assertEqual(rows[0]["case_id"], "a")


class TestCapabilities(unittest.TestCase):
	def test_evals_capabilities_registered_and_scoped(self):
		from huf.permissions import CAPABILITIES, DEFAULT_ROLE_CAPABILITIES

		caps = ("evals.read", "evals.write", "evals.run")
		for cap in caps:
			self.assertIn(cap, CAPABILITIES)
			self.assertIn(cap, DEFAULT_ROLE_CAPABILITIES["Huf Admin"])
			self.assertIn(cap, DEFAULT_ROLE_CAPABILITIES["Huf Manager"])
			for role in ("Huf User", "Huf Viewer", "Huf Gateway User"):
				self.assertNotIn(cap, DEFAULT_ROLE_CAPABILITIES[role])
