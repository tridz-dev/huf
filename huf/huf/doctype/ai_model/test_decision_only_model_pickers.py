# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Guard: nothing may pick a Decision-only AI Model as "any model".

The Decision seed adds a Decision-only AI Model that Agent validation rejects.
Code that takes the first AI Model blindly (``get_value("AI Model", {})``) then
fails on any site where that row exists.
"""

import re
import unittest
from pathlib import Path

import frappe


_APP_ROOT = Path(__file__).resolve().parents[3]

# get_value("AI Model", {}, ...) / get_value("AI Model", {"provider": x}, "name") / get_value("AI Model", filters) taking the first row.
_BLIND_PICK = re.compile(
	r"""get_value\(\s*["']AI Model["']\s*,\s*(\{\s*\}|\{\s*["']provider["']\s*:[^{}]*\})\s*(,\s*["']name["'])?\s*(\)|,\s*order_by)"""
)


class TestNoBlindModelPick(unittest.TestCase):
	def test_no_source_file_takes_first_ai_model_blindly(self):
		offenders = []
		for path in _APP_ROOT.rglob("*.py"):
			if "node_modules" in path.parts or path == Path(__file__).resolve():
				continue
			text = path.read_text(encoding="utf-8", errors="ignore")
			for match in _BLIND_PICK.finditer(text):
				line = text.count("\n", 0, match.start()) + 1
				offenders.append(f"{path.relative_to(_APP_ROOT)}:{line}")
		self.assertEqual(
			offenders,
			[],
			"Use get_first_non_decision_model() / ensure_non_decision_ai_model() instead of a bare first-AI-Model lookup.",
		)


class TestDecisionOnlyModelNeverPicked(unittest.TestCase):
	def setUp(self):
		from huf.testing.factories import make_ai_model, make_ai_provider

		frappe.set_user("Administrator")
		self.provider = make_ai_provider().name
		# Created first so a naive "first model" lookup on this provider would return it.
		self.decision = make_ai_model(provider=self.provider, modalities="Decision").name
		self.chat = make_ai_model(provider=self.provider).name

	def tearDown(self):
		frappe.db.rollback()

	def test_precondition_decision_model_is_decision_only(self):
		from huf.huf.doctype.ai_model.ai_model import is_decision_only_model

		self.assertTrue(is_decision_only_model(self.decision))

	def test_get_first_non_decision_model_skips_decision_only(self):
		from huf.huf.doctype.ai_model.ai_model import get_first_non_decision_model

		self.assertEqual(get_first_non_decision_model(self.provider), self.chat)

	def test_ensure_helper_creates_a_usable_model_when_only_decision_exists(self):
		from huf.huf.doctype.ai_model.ai_model import is_decision_only_model
		from huf.testing.factories import ensure_non_decision_ai_model, make_ai_model, make_ai_provider

		provider = make_ai_provider().name
		decision = make_ai_model(provider=provider, modalities="Decision").name
		picked = ensure_non_decision_ai_model(provider)
		self.assertNotEqual(picked, decision)
		self.assertFalse(is_decision_only_model(picked))

	def test_workspace_default_model_never_decision_only(self):
		from huf.ai.agent.agent_form_api import get_workspace_default_model, set_workspace_default_model

		with self.assertRaises(frappe.ValidationError):
			set_workspace_default_model(provider=self.provider, model=self.decision)
		frappe.db.set_single_value(
			"Agent Settings", {"default_provider": self.provider, "default_model": self.decision}
		)
		self.assertNotEqual(get_workspace_default_model().get("model"), self.decision)
