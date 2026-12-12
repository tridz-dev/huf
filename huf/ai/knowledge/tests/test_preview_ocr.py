"""Chunk preview and OCR fallback (pure logic; runs bench-less and on a bench)."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.knowledge.api import preview
from huf.ai.knowledge.ingestion import ocr as ocr_fallback


class TestClampSettings(unittest.TestCase):
	def test_defaults_come_from_source(self):
		self.assertEqual(preview.clamp_settings(None, None, 300, 20), (300, 20))

	def test_bounds(self):
		self.assertEqual(
			preview.clamp_settings(10, 9999), (preview.MIN_CHUNK_SIZE, preview.MIN_CHUNK_SIZE // 2)
		)
		self.assertEqual(preview.clamp_settings(99999, 1), (preview.MAX_CHUNK_SIZE, preview.MIN_OVERLAP))

	def test_zero_overlap_is_not_offered(self):
		# The doctype would store 0 as 50, so the preview raises it to the minimum.
		self.assertEqual(preview.clamp_settings(256, 0, 512, 50), (256, preview.MIN_OVERLAP))


def _nltk_stopwords_missing():
	"""The sentence splitter reads the NLTK stopwords corpus; tests must not depend on a downloaded copy."""
	try:
		import nltk

		nltk.data.find("corpora/stopwords")
	except (ImportError, LookupError):
		return True
	else:
		return False


class TestSplitPreview(unittest.TestCase):
	def test_blank_text_reports_no_text(self):
		out = preview.split_preview("  \n ", 256, 20)
		self.assertTrue(out["no_text"])
		self.assertEqual(out["chunks"], [])

	@unittest.skipIf(_nltk_stopwords_missing(), "NLTK stopwords corpus is not installed here (offline-safe skip)")
	def test_smaller_size_gives_more_chunks(self):
		text = " ".join(f"Sentence number {i} is here." for i in range(200))
		big = preview.split_preview(text, 512, 20)
		small = preview.split_preview(text, 100, 10)
		self.assertGreater(small["total_chunks"], big["total_chunks"])
		self.assertTrue(all(c["tokens"] > 0 for c in small["chunks"]))

	@unittest.skipIf(_nltk_stopwords_missing(), "NLTK stopwords corpus is not installed here (offline-safe skip)")
	def test_shown_chunks_are_capped(self):
		text = " ".join(f"Sentence number {i} is here." for i in range(2000))
		out = preview.split_preview(text, 100, 10)
		self.assertLessEqual(len(out["chunks"]), preview.MAX_PREVIEW_CHUNKS)
		self.assertGreater(out["total_chunks"], preview.MAX_PREVIEW_CHUNKS)


class TestOcrFallback(unittest.TestCase):
	def _extracted(self, text):
		return SimpleNamespace(text=text, character_count=len(text), metadata={"file_type": "pdf"})

	def test_text_layer_pdf_is_untouched(self):
		with patch.object(ocr_fallback, "ocr_file_text") as ocr:
			out = ocr_fallback.apply_ocr_fallback(self._extracted("hello"), "/f", "application/pdf", "a.pdf")
		ocr.assert_not_called()
		self.assertEqual(out.text, "hello")

	def test_non_pdf_is_never_ocrd(self):
		with patch.object(ocr_fallback, "ocr_file_text") as ocr:
			ocr_fallback.apply_ocr_fallback(self._extracted(""), "/f", "text/plain", "a.txt")
		ocr.assert_not_called()

	def test_scanned_pdf_gets_ocr_text(self):
		with patch.object(ocr_fallback, "ocr_file_text", return_value="scanned words"):
			out = ocr_fallback.apply_ocr_fallback(self._extracted(""), "/f", "application/pdf", "a.pdf")
		self.assertEqual(out.text, "scanned words")
		self.assertEqual(out.character_count, len("scanned words"))
		self.assertTrue(out.metadata["ocr"])

	def test_no_ocr_model_keeps_it_empty(self):
		with patch.object(ocr_fallback, "ocr_file_text", return_value=""):
			out = ocr_fallback.apply_ocr_fallback(self._extracted(""), "/f", "application/pdf", "a.pdf")
		self.assertEqual(out.text, "")
		self.assertNotIn("ocr", out.metadata)


class TestDirectIngestion(unittest.TestCase):
	def setUp(self):
		from datetime import datetime, timedelta

		from huf.ai.knowledge.ingestion import direct as direct_ingestion

		self.di = direct_ingestion
		self.now = datetime(2026, 1, 10, 12, 0)
		self.td = timedelta

	def test_status_mapping(self):
		self.assertEqual(self.di.ingestion_status_for({"status": "success"}), ("Completed", None))
		status, err = self.di.ingestion_status_for({"status": "error", "error": "boom"})
		self.assertEqual((status, err), ("Failed", "boom"))

	def test_only_web_and_text_are_recorded(self):
		self.assertTrue(self.di.should_record("URL", None, False))
		self.assertTrue(self.di.should_record("Text", "Text", True))
		self.assertFalse(self.di.should_record("File", None, False))
		self.assertFalse(self.di.should_record("URL", "Upload", True))

	def test_resync_due(self):
		self.assertFalse(self.di.is_due(None, None, self.now))
		self.assertFalse(self.di.is_due("", None, self.now))
		self.assertTrue(self.di.is_due("Daily", None, self.now))
		self.assertFalse(self.di.is_due("Daily", self.now - self.td(hours=5), self.now))
		self.assertTrue(self.di.is_due("Daily", self.now - self.td(hours=24), self.now))
		self.assertFalse(self.di.is_due("Weekly", self.now - self.td(days=3), self.now))
		self.assertTrue(self.di.is_due("Weekly", self.now - self.td(days=7), self.now))
