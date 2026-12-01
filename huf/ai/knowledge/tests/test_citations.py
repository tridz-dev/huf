from unittest import TestCase

from huf.ai.knowledge.citations import build_citations, merge_citations


class TestCitations(TestCase):
	def test_build_numbers_from_one_and_truncates(self):
		out = build_citations([{"text": "x" * 500, "source": "Docs", "title": "A", "ref": "r1", "score": 0.91234}])
		self.assertEqual(out[0]["n"], 1)
		self.assertEqual(len(out[0]["snippet"]), 240)
		self.assertEqual(out[0]["score"], 0.912)
		self.assertEqual(out[0]["source"], "Docs")

	def test_missing_fields_get_defaults(self):
		out = build_citations([{"text": None}])
		self.assertEqual(out[0]["title"], "Untitled")
		self.assertIsNone(out[0]["ref"])

	def test_merge_renumbers_across_calls(self):
		a = build_citations([{"text": "a", "source": "S"}])
		b = build_citations([{"text": "b", "source": "S"}, {"text": "c", "source": "S"}])
		merged = merge_citations(a, b)
		self.assertEqual([c["n"] for c in merged], [1, 2, 3])
