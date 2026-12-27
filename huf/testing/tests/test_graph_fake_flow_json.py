"""The fake Graph API's Flow JSON validator rejects what Meta's does: no footer, a navigating terminal footer, long labels."""

import unittest

from huf.testing.graph_fakes.flows import validation_errors


def screen(children, **extra):
	return {"id": "ADDRESS", "layout": {"type": "SingleColumnLayout", "children": children}, **extra}


FOOTER = {"type": "Footer", "label": "Done", "on-click-action": {"name": "complete", "payload": {}}}


def flow(*screens):
	return {"version": "7.0", "screens": list(screens)}


class TestFakeFlowJson(unittest.TestCase):
	def test_a_complete_form_is_valid(self):
		self.assertEqual(validation_errors(flow(screen([{"type": "TextInput", "label": "Street", "name": "street"}, FOOTER], terminal=True))), [])

	def test_a_screen_without_a_footer_is_refused(self):
		self.assertTrue(validation_errors(flow(screen([{"type": "TextInput", "label": "Street", "name": "street"}]))))

	def test_two_footers_are_refused(self):
		self.assertTrue(validation_errors(flow(screen([FOOTER, FOOTER]))))

	def test_a_terminal_screen_must_complete(self):
		navigate = {**FOOTER, "on-click-action": {"name": "navigate", "next": {"type": "screen", "name": "X"}, "payload": {}}}
		self.assertTrue(validation_errors(flow(screen([navigate], terminal=True))))
		self.assertEqual(validation_errors(flow(screen([navigate]))), [])

	def test_other_layouts_labels_and_success_id(self):
		self.assertTrue(validation_errors(flow({"id": "A", "layout": {"type": "Grid", "children": [FOOTER]}})))
		self.assertTrue(validation_errors(flow(screen([{"type": "TextInput", "label": "x" * 21, "name": "n"}, FOOTER]))))
		self.assertTrue(validation_errors(flow(screen([{"type": "Footer", "label": "x" * 36, "on-click-action": {"name": "complete"}}]))))
		self.assertTrue(validation_errors(flow({"id": "SUCCESS", "layout": {"type": "SingleColumnLayout", "children": [FOOTER]}})))
		self.assertTrue(validation_errors(flow(screen([]))))


if __name__ == "__main__":
	unittest.main()
