import unittest

from huf.huf.doctype.approved_response.approved_response import question_hash


class TestQuestionHash(unittest.TestCase):
	def test_normalises_case_and_whitespace(self):
		self.assertEqual(question_hash("  How  do I\nreset? "), question_hash("how do i reset?"))

	def test_differs_for_different_questions(self):
		self.assertNotEqual(question_hash("a"), question_hash("b"))

	def test_empty(self):
		self.assertEqual(question_hash(None), question_hash(""))
