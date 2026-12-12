"""The Knowledge Input controller must call the re-index-on-edit hooks (Track-Item: L17-wiring)."""

import unittest
from unittest.mock import MagicMock, patch

from huf.huf.doctype.knowledge_input import knowledge_input as ki


def _doc():
	doc = ki.KnowledgeInput.__new__(ki.KnowledgeInput)
	return doc


class TestKnowledgeInputWiring(unittest.TestCase):
	def test_validate_marks_the_edit_after_the_other_checks(self):
		doc = _doc()
		order = []
		with (
			patch.object(ki.KnowledgeInput, "validate_source_writable", lambda self: order.append("writable")),
			patch.object(ki.KnowledgeInput, "validate_input", lambda self: order.append("validate_input")),
			patch.object(ki.KnowledgeInput, "validate_metadata", lambda self: order.append("metadata")),
			patch.object(ki.KnowledgeInput, "compute_source_hash", lambda self: order.append("hash")),
			patch.object(ki.KnowledgeInput, "check_duplicate", lambda self: order.append("duplicate")),
			patch.object(ki, "mark_updating", lambda d: order.append(("mark_updating", d))),
		):
			doc.validate()
		self.assertEqual(order[:5], ["writable", "validate_input", "metadata", "hash", "duplicate"])
		self.assertEqual(order[5], ("mark_updating", doc))

	def test_on_update_hands_the_document_to_queue_if_edited(self):
		doc = _doc()
		queue = MagicMock()
		with patch.object(ki, "queue_if_edited", queue):
			doc.on_update()
		queue.assert_called_once_with(doc)


if __name__ == "__main__":
	unittest.main()
