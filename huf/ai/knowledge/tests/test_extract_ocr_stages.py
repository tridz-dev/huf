"""OCR/vision extract stages: pure decisions, stage behaviour with stubbed OCR, safety widening."""

import types
import unittest
from unittest.mock import patch

from huf.ai.knowledge.pipeline.base import PipelineDoc, StageContext, validate_config
from huf.ai.knowledge.pipeline.stages import extract_ocr as eo
from huf.ai.knowledge.pipeline.stages.extract_vision import ExtractVisionStage
from huf.ai.knowledge.sources.safety import DEFAULT_EXTENSIONS, IMAGE_EXTENSIONS, Limits, limits_for_stages


def _cfg(stage, **kw):
	return validate_config(stage.config_schema, kw)


def _result(pages, model="m", success=True, error=""):
	return types.SimpleNamespace(
		success=success, error=error, model=model, text="\n".join(t for _, t in pages),
		pages=[{"index": i, "text": t} for i, t in pages],
	)


class TestPureHelpers(unittest.TestCase):
	def test_auto_only_thin_pages(self):
		self.assertEqual(eo.pages_needing_ocr("auto", ["x" * 100, "", " a "], 50), [1, 2])

	def test_text_pdf_never_ocr_in_auto(self):
		self.assertEqual(eo.pages_needing_ocr("auto", ["x" * 100] * 3, 50), [])

	def test_always_and_never(self):
		self.assertEqual(eo.pages_needing_ocr("always", ["a", "b"], 50), [0, 1])
		self.assertEqual(eo.pages_needing_ocr("never", ["", ""], 50), [])

	def test_page_budget_caps(self):
		self.assertEqual(eo.page_budget(100, 10, 0, 0), 10)
		self.assertEqual(eo.page_budget(100, 0, 1.0, 0.25), 4)
		self.assertEqual(eo.page_budget(3, 50, 0, 0), 3)
		self.assertEqual(eo.page_budget(5, 50, 0.1, 0.5), 0)

	def test_merge_pages_offsets(self):
		text, offsets = eo.merge_pages(["aa", "", "cc"], {1: "OCR"})
		self.assertEqual(text, "aa\n\nOCR\n\ncc")
		self.assertEqual(offsets, [[0, 1], [4, 2], [9, 3]])

	def test_config_validation(self):
		with self.assertRaises(ValueError):
			_cfg(eo.ExtractOcrStage, strategy="sometimes")
		with self.assertRaises(ValueError):
			_cfg(eo.ExtractOcrStage, bogus=1)
		self.assertEqual(_cfg(eo.ExtractOcrStage)["strategy"], "auto")


class TestStages(unittest.TestCase):
	def _apply(self, stage, path, pages, ocr, **cfg):
		doc = PipelineDoc()
		with patch.object(eo, "resolve_input_path", return_value=path), patch.object(
			eo, "text_layer_pages", return_value=pages
		), patch.object(eo, "_run_ocr", return_value=ocr) as run:
			stage().apply(doc, StageContext(), _cfg(stage, **cfg))
		return doc, run

	def test_scanned_pdf_ocr_keeps_page_offsets(self):
		doc, run = self._apply(
			eo.ExtractOcrStage, "/f/a.pdf", ["", "", ""], _result([(0, "one"), (1, "two"), (2, "three")], "ocr-m")
		)
		self.assertEqual(run.call_args[0][3], "0,1,2")
		self.assertEqual(doc.metadata["page_offsets"], [[0, 1], [5, 2], [10, 3]])
		self.assertEqual(doc.metadata["extraction"], {"strategy": "auto", "model": "ocr-m", "ocr": True})
		self.assertEqual(doc.text, "one\n\ntwo\n\nthree")

	def test_text_pdf_auto_never_calls_ocr(self):
		doc, run = self._apply(eo.ExtractOcrStage, "/f/a.pdf", ["x" * 80, "y" * 80], None)
		run.assert_not_called()
		self.assertFalse(doc.metadata["extraction"]["ocr"])
		self.assertEqual(doc.metadata["pages"], 2)

	def test_mixed_pdf_only_thin_page_ocred(self):
		doc, run = self._apply(eo.ExtractOcrStage, "/f/a.pdf", ["x" * 80, ""], _result([(1, "scan")]))
		self.assertEqual(run.call_args[0][3], "1")
		self.assertTrue(doc.text.endswith("scan"))

	def test_never_defers(self):
		doc, run = self._apply(eo.ExtractOcrStage, "/f/a.pdf", [""], None, strategy="never")
		run.assert_not_called()
		self.assertIsNone(doc.text)

	def test_cost_cap_truncates_and_blocks(self):
		doc, run = self._apply(
			eo.ExtractOcrStage, "/f/a.pdf", [""] * 10, _result([(0, "a"), (1, "b")]), max_cost=1, cost_per_page=0.5
		)
		self.assertEqual(run.call_args[0][3], "0,1")
		with self.assertRaises(ValueError):
			self._apply(eo.ExtractOcrStage, "/f/a.pdf", [""] * 2, None, max_cost=0.1, cost_per_page=0.5)

	def test_ocr_failure_raises(self):
		with self.assertRaises(ValueError):
			self._apply(eo.ExtractOcrStage, "/f/a.pdf", [""], _result([], success=False, error="boom"))

	def test_non_ocrable_type_ignored(self):
		doc, run = self._apply(eo.ExtractOcrStage, "/f/a.docx", [""], None)
		run.assert_not_called()
		self.assertIsNone(doc.text)

	def test_image_ocr(self):
		doc, _ = self._apply(eo.ExtractOcrStage, "/f/a.png", [""], _result([(0, "hello")]))
		self.assertEqual(doc.text, "hello")
		self.assertEqual(doc.metadata["page_offsets"], [[0, 1]])

	def test_vision_stage(self):
		doc = PipelineDoc()
		with patch(
			"huf.ai.knowledge.pipeline.stages.extract_vision.resolve_input_path", return_value="/f/p.jpg"
		), patch(
			"huf.ai.knowledge.pipeline.stages.extract_vision._run_ocr", return_value=_result([(0, "a chart")], "v")
		):
			ExtractVisionStage().apply(doc, StageContext(), _cfg(ExtractVisionStage))
		self.assertEqual(doc.text, "a chart")
		self.assertEqual(doc.metadata["extraction"]["strategy"], "vision")

	def test_vision_ignores_pdf_and_cap(self):
		doc = PipelineDoc()
		with patch("huf.ai.knowledge.pipeline.stages.extract_vision.resolve_input_path", return_value="/f/a.pdf"):
			ExtractVisionStage().apply(doc, StageContext(), _cfg(ExtractVisionStage))
		self.assertIsNone(doc.text)
		with patch("huf.ai.knowledge.pipeline.stages.extract_vision.resolve_input_path", return_value="/f/p.png"):
			with self.assertRaises(ValueError):
				ExtractVisionStage().apply(
					doc, StageContext(), _cfg(ExtractVisionStage, max_cost=0.1, cost_per_file=1)
				)


class TestSafetyWidening(unittest.TestCase):
	def test_default_unchanged_without_stage(self):
		lim = Limits()
		self.assertIs(limits_for_stages(lim, ["noop"]), lim)
		self.assertNotIn(".png", lim.extensions)

	def test_widened_when_enabled(self):
		lim = limits_for_stages(Limits(), ["extract_ocr"])
		for e in IMAGE_EXTENSIONS + DEFAULT_EXTENSIONS:
			self.assertIn(e, lim.extensions)
