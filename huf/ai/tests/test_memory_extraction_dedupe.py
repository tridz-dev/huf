"""Memory capture under a Memory Policy must not store the same fact twice in one scope."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.memory import extraction


class TestExtractionDedupe(unittest.TestCase):
	def _save(self, existing, candidates):
		policy = SimpleNamespace(scope_type="Agent", capture_mode="Automatic")
		run = SimpleNamespace(conversation="C1")
		saved = MagicMock()
		with (
			patch.object(extraction.frappe, "get_all", return_value=existing),
			patch("huf.ai.memory_tools.save_memory_record", saved),
		):
			extraction._save_with_policy(candidates, policy, "A1", "u1", run, "RUN1")
		return saved

	def test_fact_already_remembered_in_the_scope_is_skipped(self):
		saved = self._save(
			[frappe._dict(title="Dog", summary_text="The user's dog is named Biscuit.")],
			[{"title": "Dog name", "summary_text": "The user's dog is named Biscuit"}],
		)
		saved.assert_not_called()

	def test_new_fact_is_saved(self):
		saved = self._save(
			[frappe._dict(title="Dog", summary_text="The user's dog is named Biscuit.")],
			[{"title": "Colour", "summary_text": "The user's favourite colour is turquoise."}],
		)
		saved.assert_called_once()

	def test_the_same_fact_twice_in_one_batch_is_saved_once(self):
		c = {"title": "Dog", "summary_text": "The user's dog is named Biscuit."}
		saved = self._save([], [c, dict(c)])
		self.assertEqual(saved.call_count, 1)


class TestExtractionPrompt(unittest.TestCase):
	def test_prompt_lists_what_is_already_remembered(self):
		rows = [frappe._dict(title="Dog", summary_text="The user's dog is named Biscuit.")]
		prompt = extraction._prompt("user: hi", False, rows)
		self.assertIn("ALREADY REMEMBERED", prompt)
		self.assertIn("Biscuit", prompt)
		self.assertLess(prompt.index("ALREADY REMEMBERED"), prompt.index("TRANSCRIPT"))

	def test_prompt_without_records_has_no_section(self):
		self.assertNotIn("ALREADY REMEMBERED", extraction._prompt("user: hi", False, []))
