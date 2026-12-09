"""Pure tests for eval case parsing and set fingerprints (no site needed)."""

from __future__ import annotations

import json
import unittest

from huf.ai.decision.evaluation import datasets as ds

QUESTIONS = {"route": "select", "urgent": "judge", "priority": "score"}


class ParseCaseRowsTests(unittest.TestCase):
	def test_json_columns(self):
		csv_text = (
			"state,expected,candidates,tags,weight\n"
			'"{""text"": ""refund""}","{""route"": ""billing"", ""urgent"": ""yes""}",a|b,vip,2\n'
		)
		cases, errors = ds.parse_case_rows(csv_text, QUESTIONS)
		self.assertEqual(errors, [])
		self.assertEqual(len(cases), 1)
		case = cases[0]
		self.assertEqual(json.loads(case["state_json"]), {"text": "refund"})
		self.assertEqual(json.loads(case["expected_json"]), {"route": "billing", "urgent": True})
		self.assertEqual(
			json.loads(case["candidates_json"]),
			[{"id": "a", "description": ""}, {"id": "b", "description": ""}],
		)
		self.assertEqual(case["tags"], "vip")
		self.assertEqual(case["weight"], 2.0)

	def test_dotted_columns(self):
		csv_text = "state.text,state.lang,expected.route,expected.priority\nhello,en,sales,0.5\n"
		cases, errors = ds.parse_case_rows(csv_text, QUESTIONS)
		self.assertEqual(errors, [])
		self.assertEqual(json.loads(cases[0]["state_json"]), {"text": "hello", "lang": "en"})
		self.assertEqual(json.loads(cases[0]["expected_json"]), {"route": "sales", "priority": 0.5})
		self.assertEqual(cases[0]["weight"], 1.0)

	def test_json_candidate_list(self):
		rows = [
			{
				"state": {"t": 1},
				"expected": {"route": "a"},
				"candidates": '[{"id":"a","description":"A"},"b"]',
			}
		]
		cases, errors = ds.parse_case_rows(rows, QUESTIONS)
		self.assertEqual(errors, [])
		self.assertEqual(
			json.loads(cases[0]["candidates_json"]),
			[{"id": "a", "description": "A"}, {"id": "b", "description": ""}],
		)

	def test_bad_json_reports_row_and_column(self):
		csv_text = 'state,expected\n"{bad","{""route"": ""a""}"\n"{""t"": 1}","{""route"": ""a""}"\n'
		cases, errors = ds.parse_case_rows(csv_text, QUESTIONS)
		self.assertEqual(len(cases), 1)
		self.assertEqual([(e["row"], e["column"]) for e in errors], [(1, "state")])

	def test_unknown_question_is_error(self):
		cases, errors = ds.parse_case_rows("state.t,expected.nope\nx,y\n", QUESTIONS)
		self.assertEqual(cases, [])
		self.assertEqual(errors[0]["column"], "expected.nope")

	def test_unknown_question_allowed_when_no_questions_known(self):
		cases, errors = ds.parse_case_rows("state.t,expected.anything\nx,y\n", {})
		self.assertEqual(errors, [])
		self.assertEqual(len(cases), 1)

	def test_judge_label_must_be_readable(self):
		_, errors = ds.parse_case_rows("state.t,expected.urgent\nx,maybe\n", QUESTIONS)
		self.assertEqual(errors[0]["column"], "expected.urgent")

	def test_bad_weight(self):
		_, errors = ds.parse_case_rows("state.t,expected.route,weight\nx,a,-1\ny,a,abc\n", QUESTIONS)
		self.assertEqual([e["row"] for e in errors], [1, 2])

	def test_missing_state_and_expected(self):
		_, errors = ds.parse_case_rows([{"tags": "x"}], QUESTIONS)
		self.assertEqual({e["column"] for e in errors}, {"state", "expected"})

	def test_bom_crlf_and_blank_rows(self):
		csv_text = "﻿state.t,expected.route\r\nhi,a\r\n,\r\nyo,b\r\n"
		cases, errors = ds.parse_case_rows(csv_text, QUESTIONS)
		self.assertEqual(errors, [])
		self.assertEqual(len(cases), 2)

	def test_size_limits(self):
		with self.assertRaises(ds.DatasetError):
			ds.parse_case_rows([{"state.t": "x"}] * (ds.MAX_IMPORT_ROWS + 1), QUESTIONS)
		with self.assertRaises(ds.DatasetError):
			ds.parse_case_rows("a" * (ds.MAX_IMPORT_BYTES + 1), QUESTIONS)
		with self.assertRaises(ds.DatasetError):
			ds.parse_case_rows(42, QUESTIONS)


class FingerprintTests(unittest.TestCase):
	def test_stable_under_key_order_and_whitespace(self):
		a = [{"state_json": '{"a": 1, "b": 2}', "expected_json": '{"q": "x"}', "weight": 1}]
		b = [{"state_json": '{"b":2,"a":1}', "expected_json": '{ "q":"x" }', "weight": 1.0}]
		self.assertEqual(ds.set_fingerprint(a), ds.set_fingerprint(b))

	def test_changes_with_label(self):
		a = [{"state_json": "{}", "expected_json": '{"q": "x"}'}]
		b = [{"state_json": "{}", "expected_json": '{"q": "y"}'}]
		self.assertNotEqual(ds.set_fingerprint(a), ds.set_fingerprint(b))


class CaseProblemsTests(unittest.TestCase):
	class Row:
		def __init__(self, **kw):
			self.__dict__.update(kw)

	def test_valid(self):
		row = self.Row(state_json="{}", candidates_json="", expected_json='{"route": "a"}')
		self.assertEqual(ds.case_problems(row, QUESTIONS), [])

	def test_problems(self):
		row = self.Row(state_json="[1]", candidates_json="{}", expected_json='{"zzz": 1}')
		self.assertEqual(len(ds.case_problems(row, QUESTIONS)), 3)


class ExpectedFromAnswersTests(unittest.TestCase):
	def test_labels_from_answers(self):
		answers = {
			"route": {"value": "a"},
			"urgent": {"value": 0.8},
			"priority": {"value": 0.25},
			"x": {"value": "q"},
		}
		out = ds._expected_from_answers(answers, QUESTIONS)
		self.assertEqual(out, {"route": "a", "urgent": True, "priority": 0.25})


if __name__ == "__main__":
	unittest.main()
