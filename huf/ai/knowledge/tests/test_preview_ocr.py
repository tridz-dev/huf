"""Chunk preview and OCR fallback (pure logic; runs bench-less and on a bench)."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.knowledge import ocr_fallback
from huf.ai.knowledge.api import preview


class TestClampSettings(unittest.TestCase):
	def test_defaults_come_from_source(self):
		self.assertEqual(preview.clamp_settings(None, None, 300, 20), (300, 20))

	def test_bounds(self):
		self.assertEqual(preview.clamp_settings(10, 9999), (preview.MIN_CHUNK_SIZE, preview.MIN_CHUNK_SIZE // 2))
		self.assertEqual(preview.clamp_settings(99999, 0), (preview.MAX_CHUNK_SIZE, 0))

	def test_zero_overlap_is_respected(self):
		self.assertEqual(preview.clamp_settings(256, 0, 512, 50), (256, 0))


class TestSplitPreview(unittest.TestCase):
	def test_blank_text_reports_no_text(self):
		out = preview.split_preview("  \n ", 256, 20)
		self.assertTrue(out["no_text"])
		self.assertEqual(out["chunks"], [])

	def test_smaller_size_gives_more_chunks(self):
		text = " ".join(f"Sentence number {i} is here." for i in range(200))
		big = preview.split_preview(text, 512, 20)
		small = preview.split_preview(text, 64, 8)
		self.assertGreater(small["total_chunks"], big["total_chunks"])
		self.assertTrue(all(c["tokens"] > 0 for c in small["chunks"]))

	def test_shown_chunks_are_capped(self):
		text = " ".join(f"Sentence number {i} is here." for i in range(2000))
		out = preview.split_preview(text, 64, 0)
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
