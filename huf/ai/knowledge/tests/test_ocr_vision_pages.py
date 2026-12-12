"""T0: vision transcription paths with a faked completion call and tiny generated PDFs.
Covers _process_with_vision_model, ocr_pipeline._vision_pages/_parse_pages and clean_vision_text edge cases.
No DB, no network, no LLM."""

import asyncio
import os
import shutil
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, patch

from huf.ai import ocr_engine as oe
from huf.ai.handlers import ocr_pipeline as op

try:
	import pypdfium2 as pdfium
except ImportError:  # pragma: no cover
	pdfium = None


def _completion(text):
	msg = types.SimpleNamespace(content=text)
	return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])


class Tmp(unittest.TestCase):
	def setUp(self):
		self.dir = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.dir, True)

	def pdf(self, pages, name="t.pdf"):
		path = os.path.join(self.dir, name)
		doc = pdfium.PdfDocument.new()
		for _ in range(pages):
			doc.new_page(80, 80)
		doc.save(path)
		doc.close()
		return path

	def png(self, name="t.png"):
		path = os.path.join(self.dir, name)
		with open(path, "wb") as f:
			f.write(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
		return path


def _run_vision(path, mime, completion, **kw):
	with patch("huf.ai.providers.litellm._litellm_completion_with_retry", completion), patch.object(oe, "_log_error"):
		return asyncio.run(oe._process_with_vision_model(path, "m", "k", mime, "t", **kw))


@unittest.skipIf(pdfium is None, "pypdfium2 not installed")
class TestProcessWithVisionModel(Tmp):
	def _images(self, completion):
		content = completion.await_args.kwargs["messages"][0]["content"]
		return [c for c in content if c["type"] == "image_url"], content[0]["text"]

	def test_image_sent_as_data_url(self):
		comp = AsyncMock(return_value=_completion("hello"))
		res = _run_vision(self.png(), "image/png", comp)
		self.assertTrue(res.success)
		imgs, _ = self._images(comp)
		self.assertEqual(len(imgs), 1)
		self.assertTrue(imgs[0]["image_url"]["url"].startswith("data:image/png;base64,"))
		self.assertEqual(res.pages, [{"index": 0, "text": "hello"}])
		self.assertEqual(comp.await_args.kwargs["api_key"], "k")

	def test_pdf_pages_capped_at_15(self):
		comp = AsyncMock(return_value=_completion("x"))
		_run_vision(self.pdf(20), "application/pdf", comp)
		imgs, _ = self._images(comp)
		self.assertEqual(len(imgs), 15)
		self.assertTrue(imgs[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

	def test_page_index_renders_single_page_and_reports_index(self):
		comp = AsyncMock(return_value=_completion("p3"))
		res = _run_vision(self.pdf(5), "application/pdf", comp, page_index=3)
		imgs, _ = self._images(comp)
		self.assertEqual(len(imgs), 1)
		self.assertEqual(res.pages, [{"index": 3, "text": "p3"}])

	def test_page_index_out_of_range_is_failure_not_exception(self):
		comp = AsyncMock(return_value=_completion("x"))
		res = _run_vision(self.pdf(2), "application/pdf", comp, page_index=9)
		self.assertFalse(res.success)
		self.assertIn("Vision model error", res.error)
		comp.assert_not_awaited()

	def test_zero_page_pdf_fails_cleanly(self):
		# pdfium cannot open a page-less document; the engine reports a failure instead of raising.
		comp = AsyncMock(return_value=_completion("empty"))
		res = _run_vision(self.pdf(0), "application/pdf", comp)
		self.assertFalse(res.success)
		self.assertIn("Vision model error", res.error)
		comp.assert_not_awaited()

	def test_corrupt_pdf_fails_cleanly(self):
		path = os.path.join(self.dir, "bad.pdf")
		open(path, "wb").write(b"garbage")
		res = _run_vision(path, "application/pdf", AsyncMock(return_value=_completion("x")))
		self.assertFalse(res.success)

	def test_transcribe_prompt_differs(self):
		comp = AsyncMock(return_value=_completion("x"))
		_run_vision(self.png(), "image/png", comp, transcribe=True)
		_, prompt = self._images(comp)
		self.assertIn("ONLY the transcribed text", prompt)
		comp2 = AsyncMock(return_value=_completion("x"))
		_run_vision(self.png(), "image/png", comp2)
		self.assertNotIn("ONLY the transcribed text", self._images(comp2)[1])

	def test_provider_error_becomes_failed_result(self):
		comp = AsyncMock(side_effect=RuntimeError("429 rate limited"))
		res = _run_vision(self.png(), "image/png", comp)
		self.assertFalse(res.success)
		self.assertIn("429", res.error)
		self.assertEqual(res.strategy, "vision")

	def test_none_and_empty_content_is_empty_success(self):
		for content in (None, ""):
			res = _run_vision(self.png(), "image/png", AsyncMock(return_value=_completion(content)))
			self.assertTrue(res.success)
			self.assertEqual(res.text, "")

	def test_oversize_file_rejected_before_call(self):
		comp = AsyncMock()
		with patch("os.path.getsize", return_value=oe._MAX_BASE64_FILE_SIZE + 1):
			res = _run_vision(self.png(), "image/png", comp)
		self.assertFalse(res.success)
		self.assertIn("too large", res.error)
		comp.assert_not_awaited()


class TestParsePages(Tmp):
	def test_explicit_pages(self):
		self.assertEqual(op._parse_pages("0,2", "/x"), [0, 2])
		self.assertEqual(op._parse_pages(" 1 , ,3", "/x"), [1, 3])

	def test_non_digits_dropped(self):
		self.assertEqual(op._parse_pages("a,-1,2", "/x"), [2])

	def test_unreadable_pdf_defaults_to_first_page(self):
		self.assertEqual(op._parse_pages(None, "/nonexistent.pdf"), [0])

	@unittest.skipIf(pdfium is None, "pypdfium2 not installed")
	def test_all_pages_capped_at_50(self):
		self.assertEqual(op._parse_pages(None, self.pdf(60)), list(range(50)))
		self.assertEqual(op._parse_pages(None, self.pdf(3, "s.pdf")), [0, 1, 2])

	@unittest.skipIf(pdfium is None, "pypdfium2 not installed")
	def test_zero_page_pdf_falls_back_to_page_zero(self):
		self.assertEqual(op._parse_pages(None, self.pdf(0)), [0])


class TestVisionPages(Tmp):
	def _run(self, mime, path, side_effect, pages=None):
		fake = AsyncMock(side_effect=side_effect)
		with patch.object(oe, "_process_with_vision_model", fake):
			res = asyncio.run(op._vision_pages(path, "m", "k", mime, pages))
		return res, fake

	def _ok(self, text):
		return oe.ExtractionResult(success=True, text=text, strategy="vision", model="m")

	def test_pdf_pages_keep_their_index(self):
		seq = iter(["a", "", "c"])
		res, fake = self._run("application/pdf", "/x.pdf", lambda *a, **k: self._ok(next(seq)), pages="0,2,5")
		self.assertTrue(res.success)
		self.assertEqual(res.pages, [{"index": 0, "text": "a"}, {"index": 2, "text": ""}, {"index": 5, "text": "c"}])
		self.assertEqual(res.text, "a\n\n\n\nc")
		self.assertEqual([c.kwargs["page_index"] for c in fake.await_args_list], [0, 2, 5])
		self.assertTrue(all(c.kwargs["transcribe"] for c in fake.await_args_list))

	def test_mid_document_failure_returns_that_failure(self):
		results = iter([self._ok("a"), oe.ExtractionResult(success=False, error="Vision model error: 500")])
		res, fake = self._run("application/pdf", "/x.pdf", lambda *a, **k: next(results), pages="0,1,2")
		self.assertFalse(res.success)
		self.assertIn("500", res.error)
		self.assertEqual(fake.await_count, 2)  # page 2 never attempted

	def test_non_pdf_single_call(self):
		res, fake = self._run("image/png", "/x.png", lambda *a, **k: self._ok("img"))
		self.assertEqual(res.text, "img")
		self.assertEqual(fake.await_count, 1)
		self.assertNotIn("page_index", fake.await_args.kwargs)

	def test_mime_case_insensitive(self):
		self.assertTrue(op._is_pdf_mime("Application/PDF"))
		self.assertFalse(op._is_pdf_mime(None))


class TestCleanVisionTextEdges(unittest.TestCase):
	c = staticmethod(op.clean_vision_text)

	def test_empty_and_none(self):
		self.assertEqual(self.c(None), "")
		self.assertEqual(self.c(""), "")
		self.assertEqual(self.c("   \n\n "), "")

	def test_preamble_only(self):
		self.assertEqual(self.c("Here is the extracted text:"), "")

	def test_nested_fences_removed(self):
		self.assertEqual(self.c("```markdown\n```\nA\n```\n```"), "A")

	def test_unicode_preserved(self):
		self.assertEqual(self.c("**Café** 東京 — 100 €"), "Café 東京 — 100 €")

	def test_number_then_hash_line_kept(self):
		self.assertEqual(self.c("12 # of units"), "12 # of units")
		self.assertEqual(self.c("# Title\n3 # x"), "Title\n3 # x")

	def test_arithmetic_stars_kept(self):
		self.assertEqual(self.c("2 * 3 * 4"), "2 * 3 * 4")

	def test_bold_stars_stripped_document_current_behaviour(self):
		# A literal **word** in real content is indistinguishable from emphasis and is stripped.
		self.assertEqual(self.c("use **kwargs here"), "use **kwargs here")
		self.assertEqual(self.c("a **b** c"), "a b c")

	def test_crlf_and_blank_runs_collapsed(self):
		self.assertEqual(self.c("a\r\n\r\n\r\n\r\nb"), "a\n\nb")

	def test_hr_lines_dropped_table_pipes_kept(self):
		self.assertEqual(self.c("| a | b |\n---\n| 1 | 2 |"), "| a | b |\n| 1 | 2 |")

	def test_closing_chatter_removed(self):
		self.assertEqual(self.c("A\n\nLet me know if you need anything else."), "A")
