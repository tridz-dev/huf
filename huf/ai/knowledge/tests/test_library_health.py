"""Library list model and failure-reason mapping (pure, no bench needed)."""

import unittest

from huf.ai.knowledge.library.health import evaluate_health, fold_counts, sort_rows, summarize
from huf.ai.knowledge.library.reasons import as_page, friendly_reason, item_reason


def counts(total=0, indexed=0, pending=0, failed=0, skipped=0):
	return {"total": total, "indexed": indexed, "pending": pending, "failed": failed, "skipped": skipped}


class TestHealth(unittest.TestCase):
	def test_rules(self):
		self.assertEqual(evaluate_health(1, "Ready", counts(3, 3)), "paused")
		self.assertEqual(evaluate_health(0, "Error", counts(3, 3)), "broken")
		# Failed documents explain a source Error: search still runs over the ready ones.
		self.assertEqual(evaluate_health(0, "Error", counts(3, 2, 0, 1)), "attention")
		self.assertEqual(evaluate_health(0, "Ready", counts(3, 1, 2)), "updating")
		self.assertEqual(evaluate_health(0, "Rebuilding", counts(3, 3)), "updating")
		self.assertEqual(evaluate_health(0, "Ready", counts()), "empty")
		self.assertEqual(evaluate_health(0, "Ready", counts(3, 2, 0, 1)), "attention")
		self.assertEqual(evaluate_health(0, "Ready", counts(3, 3)), "ready")

	def test_fold_counts_keeps_skipped_apart(self):
		rows = [
			{"status": "Indexed", "count": 2},
			{"status": "Error", "count": 1},
			{"status": "Skipped", "count": 5},
			{"status": "Processing", "count": 1},
		]
		self.assertEqual(fold_counts(rows), counts(4, 2, 1, 1, 5))

	def test_summary_and_sort(self):
		rows = [
			{"name": "a", "source_name": "A", "health": "ready", "modified": "2026-01-01"},
			{"name": "b", "source_name": "B", "health": "broken", "modified": "2026-01-02"},
			{"name": "c", "source_name": "C", "health": "ready", "modified": "2026-01-03"},
		]
		s = summarize(rows)
		self.assertEqual((s["total"], s["ready"], s["broken"]), (3, 2, 1))
		self.assertEqual([r["name"] for r in sort_rows(rows, "attention")], ["b", "c", "a"])
		self.assertEqual([r["name"] for r in sort_rows(rows, "name")], ["a", "b", "c"])
		self.assertEqual([r["name"] for r in sort_rows(rows, "recent")], ["c", "b", "a"])


class TestReasons(unittest.TestCase):
	def test_maps_known_errors(self):
		self.assertIn("API key", friendly_reason("Pinecone returned 401 Unauthorized"))
		self.assertIn("Rate limited", friendly_reason("429 Too Many Requests"))
		self.assertIn("rebuild", friendly_reason("index expects 1536 dimensions, got 768"))

	def test_never_leaks_raw_text(self):
		raw = "Traceback (most recent call last): File x.py line 3 KeyError 'foo'"
		self.assertEqual(friendly_reason(raw), "We could not read this file.")
		self.assertEqual(
			friendly_reason(raw, source=True), "Search is unavailable. Open the source to see why."
		)
		self.assertEqual(friendly_reason(None), "We could not read this file.")


class TestPageWording(unittest.TestCase):
	def test_url_items_say_page(self):
		self.assertEqual(as_page("We could not read this file."), "We could not read this page.")
		self.assertEqual(item_reason("boom", url="https://x.test/a"), "We could not read this page.")
		self.assertEqual(item_reason("boom", url="https://x.test/a", file_name="a.pdf"), "We could not read this file.")
		self.assertEqual(item_reason("boom"), "We could not read this file.")
