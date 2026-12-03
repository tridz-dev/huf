"""C1: answers saved from real Claude runs (r5chhspgtk, rnl5taf6sb) and a Gemini filename-only run."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..")))

from huf.ai.knowledge.citations.postcheck import normalize_answer  # noqa: E402


def _cits(titles):
	return [{"n": i, "title": t} for i, t in enumerate(titles, 1)]


R5 = _cits([
	"01-refund-policy.txt", "02-shipping-policy.txt", "03-store-hours.txt", "01-refund-policy.txt",
	"04-warranty.txt", "03-store-hours.txt", "02-shipping-policy.txt", "06-privacy.txt",
])
R5_ANSWER = (
	"Refunds within 30 days [1].\n\nApproved claims are repaired or replaced within 10 business days [2].\n\n"
	"Sources:\n[1] Refund Policy, 01-refund-policy.txt (Store Keyword and Store Smart)\n"
	"[2] Warranty, 04-warranty.txt (Store Smart)"
)
RN = _cits([
	"03-store-hours.txt", "01-refund-policy.txt", "05-loyalty-points.txt", "02-shipping-policy.txt",
	"06-privacy.txt", "05-loyalty-points.txt",
])
RN_ANSWER = (
	"Open 10 am to 6 pm on Saturdays. [1] (03-store-hours.txt)\n\nA $10 discount requires 200 points. "
	"[2] (05-loyalty-points.txt)\n\nPoints expire after 12 months. [2]\n\n**Sources**\n"
	"1. Store Smart, 03-store-hours.txt\n2. Store Smart, 05-loyalty-points.txt"
)
Q3 = _cits(["04-warranty.txt", "01-refund-policy.txt", "02-shipping-policy.txt", "03-store-hours.txt"])
Q3_ANSWER = (
	"We do not offer price match.\n\nCall Monday to Friday 8:00 AM to 6:00 PM [Store Hours, `03-store-hours.txt`]."
)


class TestPostcheck(unittest.TestCase):
	def test_renumbered_claude_answer_is_remapped_and_list_dropped(self):
		r = normalize_answer(R5_ANSWER, R5)
		self.assertIn("within 10 business days [5].", r["text"])
		self.assertNotIn("Sources:", r["text"])
		self.assertEqual(r["cited"], [1, 5])
		self.assertEqual(r["cited_via"], "marker")
		self.assertEqual(r["mapped"], {2: 5})
		self.assertTrue(r["dropped_sources"])

	def test_second_real_example(self):
		r = normalize_answer(RN_ANSWER, RN)
		self.assertIn("200 points. [3] (05-loyalty-points.txt)", r["text"])
		self.assertIn("12 months. [3]", r["text"])
		self.assertNotIn("**Sources**", r["text"])
		self.assertEqual(r["cited"], [1, 3])

	def test_out_of_range_marker_is_stripped(self):
		r = normalize_answer("Free shipping over 50 dollars [9] and 4.99 otherwise [2].", RN)
		self.assertEqual(r["stripped"], [9])
		self.assertEqual(r["cited"], [2])
		self.assertNotIn("[9]", r["text"])

	def test_filename_reference_without_markers(self):
		r = normalize_answer(Q3_ANSWER, Q3)
		self.assertEqual(r["cited"], [4])
		self.assertEqual(r["cited_via"], "filename")
		self.assertIn("6:00 PM [4].", r["text"])

	def test_bare_source_filename(self):
		r = normalize_answer("Returns take 5 days. Source: 01-refund-policy.txt", Q3)
		self.assertEqual(r["cited"], [2])
		self.assertTrue(r["text"].endswith("[2]"))

	def test_sources_tail_with_prose_is_kept(self):
		text = "Answer [1].\n\nSources:\nNone of these documents cover that, please ask support."
		r = normalize_answer(text, RN)
		self.assertFalse(r["dropped_sources"])
		self.assertEqual(r["text"], text)

	def test_no_citations_no_change(self):
		r = normalize_answer("Hello there.", [])
		self.assertEqual((r["text"], r["cited"]), ("Hello there.", []))


class TestToolText(unittest.TestCase):
	def test_passage_labels_and_no_results_message(self):
		from huf.ai.knowledge.citations.prompt import CITE_INSTRUCTION, NO_COVERAGE, passage_label

		self.assertEqual(passage_label(6, "Warranty"), "[6] Warranty")
		self.assertIn("never renumber", CITE_INSTRUCTION)
		self.assertIn("Sources or References list", CITE_INSTRUCTION)
		self.assertIn("The documents do not cover this. Do not state a policy you did not find.", NO_COVERAGE)
