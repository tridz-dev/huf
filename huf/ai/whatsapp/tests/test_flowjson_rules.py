# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Meta's screen rules (``huf.ai.flowjson.rules``) with the Footer inside a ``Form``, where Meta's own examples put it (Q-30)."""

import unittest

from huf.ai.flowjson.rules import layout_problems

COMPLETE = {"name": "complete", "payload": {"building": "${form.building}"}}


def _screen(children, **extra):
	return {"id": "ADDRESS", "title": "Address", "layout": {"type": "SingleColumnLayout", "children": children}, **extra}


def _form(*inner):
	return {"type": "Form", "name": "form", "children": list(inner)}


def _codes(screen):
	return {code for _path, code, _msg in layout_problems(screen)}


class TestFlowJsonRulesForm(unittest.TestCase):
	def test_footer_inside_form_is_accepted(self):
		screen = _screen([_form({"type": "TextInput", "name": "building", "label": "Building"}, {"type": "Footer", "label": "Done", "on-click-action": COMPLETE})], terminal=True)
		self.assertEqual(layout_problems(screen), [])

	def test_form_without_footer_is_refused(self):
		self.assertEqual(_codes(_screen([_form({"type": "TextInput", "name": "a", "label": "A"})])), {"form.no_footer"})

	def test_footer_in_form_and_in_layout_is_two_footers(self):
		footer = {"type": "Footer", "label": "Next", "on-click-action": COMPLETE}
		self.assertEqual(_codes(_screen([_form(footer), dict(footer)])), {"form.many_footers"})

	def test_terminal_footer_in_form_must_complete(self):
		nav = {"type": "Footer", "label": "Next", "on-click-action": {"name": "navigate", "next": {"type": "screen", "name": "X"}, "payload": {}}}
		found = layout_problems(_screen([_form(nav)], terminal=True))
		self.assertEqual([(p, c) for p, c, _m in found], [("layout/children/0/children/0/on-click-action", "form.terminal_footer")])

	def test_label_caps_apply_inside_form(self):
		long_input = {"type": "TextInput", "name": "a", "label": "x" * 21}
		long_footer = {"type": "Footer", "label": "y" * 36, "on-click-action": COMPLETE}
		found = layout_problems(_screen([_form(long_input, long_footer)], terminal=True))
		self.assertEqual(
			sorted(p for p, c, _m in found if c == "form.label_too_long"),
			["layout/children/0/children/0/label", "layout/children/0/children/1/label"],
		)

	def test_direct_footer_still_accepted(self):
		self.assertEqual(layout_problems(_screen([{"type": "Footer", "label": "Go", "on-click-action": COMPLETE}], terminal=True)), [])
