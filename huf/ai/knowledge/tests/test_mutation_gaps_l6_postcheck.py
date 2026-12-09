# ruff: noqa: TRY003
"""Mutation-audit gap tests for lane L6-CITATIONS-SERVER (postcheck + prompt), Track-Item: AUDIT-MUT-2."""

import ast
import json
import os
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.knowledge.citations.postcheck import mark_run_citations, normalize_answer
from huf.ai.knowledge.citations.prompt import passage_label


def _cits(titles, start=1):
	return [{"n": i, "title": t} for i, t in enumerate(titles, start)]


TITLES = ["01-refund-policy.txt", "02-shipping-policy.txt", "03-store-hours.txt"]


class TestMarkerParsing(unittest.TestCase):
	def test_markdown_link_marker_is_left_alone(self):
		r = normalize_answer("See [1](http://x.test) and the hours [3].", _cits(TITLES))
		self.assertIn("[1](http://x.test)", r["text"])
		self.assertEqual(r["cited"], [3])

	def test_three_digit_marker_is_recognised(self):
		r = normalize_answer("Deep citation [120].", [{"n": 120, "title": "a.txt"}])
		self.assertEqual(r["cited"], [120])

	def test_none_answer_is_treated_as_empty(self):
		r = normalize_answer(None, _cits(TITLES))
		self.assertEqual((r["text"], r["cited"], r["stripped"]), ("", [], []))


class TestSourcesTail(unittest.TestCase):
	def test_last_sources_heading_is_the_tail(self):
		text = "Sources:\nthe policy documents are listed below\n\nAnswer [1].\n\nSources:\n[1] 01-refund-policy.txt"
		r = normalize_answer(text, _cits(TITLES))
		self.assertTrue(r["dropped_sources"])
		self.assertEqual(r["text"], "Sources:\nthe policy documents are listed below\n\nAnswer [1].")

	def test_tail_mixing_list_and_prose_is_kept(self):
		text = (
			"Answer [1].\n\nSources:\n[1] 01-refund-policy.txt\nPlease also ask support about the warranty."
		)
		r = normalize_answer(text, _cits(TITLES))
		self.assertFalse(r["dropped_sources"])
		self.assertEqual(r["text"], text)

	def test_heading_without_items_is_not_a_tail(self):
		text = "Answer [1].\n\nSources:"
		r = normalize_answer(text, _cits(TITLES))
		self.assertFalse(r["dropped_sources"])
		self.assertEqual(r["text"], text)

	def test_trailing_rule_before_sources_is_removed(self):
		text = "Answer [1].\n\n---\n\nSources:\n- 01-refund-policy.txt"
		r = normalize_answer(text, _cits(TITLES))
		self.assertEqual(r["text"], "Answer [1].")


class TestRewriting(unittest.TestCase):
	def test_punctuation_gap_is_only_closed_after_a_stripped_marker(self):
		r = normalize_answer("Open 9 to 5 [1] .", _cits(TITLES))
		self.assertEqual(r["text"], "Open 9 to 5 [1] .")
		r = normalize_answer("Open 9 to 5 [9] .", _cits(TITLES))
		self.assertEqual(r["text"], "Open 9 to 5.")

	def test_uncited_answer_reports_no_method(self):
		self.assertIsNone(normalize_answer("Hello", _cits(TITLES))["cited_via"])

	def test_bracketed_filename_matches_case_insensitively_as_one_unit(self):
		r = normalize_answer("Open daily [03-STORE-HOURS.TXT].", _cits(TITLES))
		self.assertEqual((r["text"], r["cited"]), ("Open daily [3].", [3]))

	def test_source_prefix_is_consumed_with_bare_filename(self):
		r = normalize_answer("Returns take 5 days. Source: 01-refund-policy.txt", _cits(TITLES))
		self.assertEqual(r["text"], "Returns take 5 days. [1]")


class TestMarkRunCitations(unittest.TestCase):
	def _run(self, stored, answer, get_error=None):
		db = MagicMock()
		if get_error:
			db.get_value.side_effect = get_error
		else:
			db.get_value.return_value = stored
		with patch.object(frappe, "db", db, create=True), patch.object(frappe, "log_error") as log:
			result = mark_run_citations("RUN-1", answer)
		return result, db, log

	def test_no_citations_writes_nothing(self):
		for stored in (None, "", "[]"):
			result, db, _ = self._run(stored, "Answer [1].")
			self.assertIsNone(result)
			db.set_value.assert_not_called()

	def test_cited_flags_follow_the_answer_and_modified_is_untouched(self):
		stored = json.dumps(_cits(TITLES))
		result, db, _ = self._run(stored, "Hours are 9 to 5 [3].")
		self.assertEqual(result["cited"], [3])
		args, kwargs = db.set_value.call_args
		self.assertEqual(args[:3], ("Agent Run", "RUN-1", "knowledge_citations"))
		self.assertIs(kwargs["update_modified"], False)
		saved = {c["n"]: c for c in json.loads(args[3])}
		self.assertEqual([saved[n]["cited"] for n in (1, 2, 3)], [False, False, True])
		self.assertEqual([saved[n]["cited_via"] for n in (1, 2, 3)], [None, None, "marker"])

	def test_failure_is_logged_not_raised(self):
		result, db, log = self._run(None, "x", get_error=RuntimeError("db down"))
		self.assertIsNone(result)
		log.assert_called_once()
		db.set_value.assert_not_called()


class TestPassageLabel(unittest.TestCase):
	def test_missing_title_is_untitled(self):
		self.assertEqual(passage_label(3, None), "[3] Untitled")
		self.assertEqual(passage_label(3, ""), "[3] Untitled")


def _calls_in(path, func_name):
	root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
	tree = ast.parse(open(os.path.join(root, path), encoding="utf-8").read())
	for node in ast.walk(tree):
		if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name == func_name:
			return [
				c.func.id if isinstance(c.func, ast.Name) else getattr(c.func, "attr", "")
				for c in ast.walk(node)
				if isinstance(c, ast.Call)
			]
	raise AssertionError(f"{func_name} not found in {path}")


class TestWiring(unittest.TestCase):
	"""The run paths are too large to execute offline; a lost post-check call is the regression to catch."""

	def test_final_answer_is_post_checked_in_blocking_and_streaming_runs(self):
		self.assertIn("_execute_agent_run_impl", _calls_in("agent/integration.py", "_execute_agent_run"))
		self.assertIn("mark_run_citations", _calls_in("agent/integration.py", "_execute_agent_run_impl"))
		self.assertIn("mark_run_citations", _calls_in("agent/integration.py", "_run_agent_stream_impl"))


class TestToolOutputCarriesCitationInstruction(unittest.TestCase):
	def test_results_block_tells_the_model_how_to_cite(self):
		from huf.ai.knowledge import tool as t
		from huf.ai.knowledge.citations.prompt import CITE_INSTRUCTION

		row = {"text": "T", "title": "Refunds", "score": 0.9, "source": "KS"}
		with (
			patch.object(t, "_get_allowed_knowledge_sources", return_value=["KS"]),
			patch.object(t, "_agent_search_settings", return_value=(None, "semantic")),
			patch.object(t, "_knowledge_search", return_value=[row]),
			patch.object(t, "reserve_citations", return_value=[{"n": 4}]),
		):
			out = t.handle_knowledge_search("A", "refund?")
		self.assertIn(CITE_INSTRUCTION, out)
		self.assertIn("## [4] Refunds", out)
