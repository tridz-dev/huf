# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Unit tests for the pure helpers in erpnext_knowledge_seed (playbook sync).

No database or bench needed: run with
`python3 huf/huf/test_erpnext_knowledge_seed.py` from the app root
(frappe is stubbed when it isn't importable), or via `bench run-tests`.
"""

import sys
import types
import unittest

try:
	import frappe  # noqa: F401
except ImportError:  # plain-python run without a bench
	_stub = types.ModuleType("frappe")
	_stub.logger = lambda *_a, **_k: types.SimpleNamespace(
		warning=lambda *a, **k: None, info=lambda *a, **k: None
	)
	sys.modules["frappe"] = _stub

import importlib.util
import os

# Load by path: importing the `huf` package itself pulls in frappe.
def _load(name, fname):
	spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(__file__), fname))
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


playbook = _load("erpnext_playbook", "erpnext_playbook.py")
if "huf.huf.erpnext_playbook" not in sys.modules:
	try:
		import huf.huf.erpnext_playbook  # noqa: F401
	except ImportError:  # no bench: let the seed module import the path-loaded copy
		sys.modules.setdefault("huf", types.ModuleType("huf"))
		sys.modules.setdefault("huf.huf", types.ModuleType("huf.huf"))
		sys.modules["huf.huf.erpnext_playbook"] = playbook
seed = _load("erpnext_knowledge_seed", "erpnext_knowledge_seed.py")

CARD = """---
card_id: naming-series
title: Set up naming series
aliases: [document numbering, series prefix]
---
# Body
steps
"""


class TestFrontMatter(unittest.TestCase):
	def test_parses_meta_and_body(self):
		meta, body = seed.parse_front_matter(CARD)
		self.assertEqual(meta["card_id"], "naming-series")
		self.assertEqual(meta["aliases"], ["document numbering", "series prefix"])
		self.assertTrue(body.lstrip().startswith("# Body"))

	def test_no_front_matter(self):
		self.assertEqual(seed.parse_front_matter("# Hi"), ({}, "# Hi"))

	def test_unterminated_or_invalid_yaml(self):
		self.assertEqual(seed.parse_front_matter("---\ncard_id: x\n")[0], {})
		self.assertEqual(seed.parse_front_matter("---\na: [\n---\nbody")[0], {})

	def test_card_summary_fallbacks(self):
		self.assertEqual(seed.card_summary("x.md", CARD), ("naming-series", "Set up naming series"))
		self.assertEqual(seed.card_summary("bom.md", "no meta"), ("bom", "bom"))


class TestInstructions(unittest.TestCase):
	def test_index_lists_cards_and_rule(self):
		text = seed.build_playbook_instructions([("bom", "Bill of Materials"), ("fiscal-year", "Fiscal Year")])
		self.assertIn("- bom — Bill of Materials", text)
		self.assertIn("- fiscal-year — Fiscal Year", text)
		self.assertIn("answer from that card", text)
		self.assertIn("/app/", text)
		self.assertIn("erpnext_*", text)

	def test_deterministic(self):
		cards = [("a", "A")]
		self.assertEqual(seed.build_playbook_instructions(cards), seed.build_playbook_instructions(cards))


class TestChangeDetection(unittest.TestCase):
	def test_plan(self):
		files = {"a.md": "same", "b.md": "new text", "c.md": "brand new"}
		existing = {
			"a.md": ("KI-1", seed.sha256_text("same")),
			"b.md": ("KI-2", seed.sha256_text("old text")),
			"gone.md": ("KI-3", "x"),
		}
		self.assertEqual(
			seed.plan_playbook_sync(files, existing),
			(["c.md"], [("b.md", "KI-2")], ["KI-3"]),
		)

	def test_noop_when_unchanged(self):
		files = {"a.md": "t"}
		self.assertEqual(
			seed.plan_playbook_sync(files, {"a.md": ("KI-1", seed.sha256_text("t"))}), ([], [], [])
		)

	def test_skill_refresh_guard(self):
		old, new = "old index", "new index"
		self.assertTrue(seed.should_refresh_skill(old, seed.sha256_text(old), new))
		# user edited the skill: stored hash no longer matches
		self.assertFalse(seed.should_refresh_skill("edited", seed.sha256_text(old), new))
		# unknown history: leave alone
		self.assertFalse(seed.should_refresh_skill(old, None, new))
		# nothing changed
		self.assertFalse(seed.should_refresh_skill(new, seed.sha256_text(new), new))


class TestSections(unittest.TestCase):
	def test_new_sections_registered(self):
		for key, skill in (
			("manufacturing", "erpnext_manufacturing"),
			("accounting", "erpnext_accounting"),
			("customization", "frappe_customization"),
		):
			self.assertEqual(seed.SECTIONS[key]["skill_name"], skill)
			self.assertEqual(seed.SECTIONS[key]["source_name"], f"erpnext-{key}-docs")


if __name__ == "__main__":
	unittest.main()
