"""T0: opt-in ``fallback_local`` of the extract_ocr stage. Fake engine, stubbed provider OCR; no DB, network or LLM."""

import types
import unittest
from unittest.mock import patch

from huf.ai.handlers import local_ocr_engine as lo
from huf.ai.knowledge.pipeline.base import PipelineDoc, StageContext, validate_config
from huf.ai.knowledge.pipeline.stages import extract_ocr as eo


class FakeEngine:
	name = "fake-local"

	def __init__(self, pages=None, reason=None, boom=False):
		self.pages, self.reason, self.boom, self.calls = pages or {}, reason, boom, []

	def unavailable_reason(self, path):
		return self.reason

	def ocr_pages(self, path, indexes):
		self.calls.append(list(indexes))
		if self.boom:
			raise RuntimeError("/srv/secret/path.py line 3 {boom}")
		return self.pages


def _fail(error="provider is unreachable"):
	return types.SimpleNamespace(success=False, error=error, model=None, text="", pages=[])


def _ok():
	return types.SimpleNamespace(success=True, error="", model="prov", text="P", pages=[{"index": 0, "text": "P"}])


class TestFallbackLocal(unittest.TestCase):
	def apply(self, engine, provider, path="/f/a.pdf", page_texts=("", ""), **cfg):
		cfg = validate_config(eo.ExtractOcrStage.config_schema, cfg)
		doc = PipelineDoc()
		prev = lo.get_engine()
		lo.set_engine(engine)
		try:
			with patch.object(eo, "resolve_input_path", return_value=path), \
					patch.object(eo, "text_layer_pages", return_value=list(page_texts)), \
					patch.object(eo, "_run_ocr", side_effect=provider if isinstance(provider, Exception) else None,
								return_value=None if isinstance(provider, Exception) else provider):
				eo.ExtractOcrStage().apply(doc, StageContext(), cfg)
		finally:
			lo.set_engine(prev)
		return doc

	def test_default_off_and_schema(self):
		self.assertIs(eo.ExtractOcrStage.config_schema["fallback_local"]["default"], False)
		eng = FakeEngine({0: "a", 1: "b"})
		with self.assertRaisesRegex(ValueError, "^OCR failed: "):
			self.apply(eng, _fail())
		self.assertEqual(eng.calls, [])

	def test_provider_failure_uses_local_and_records_it(self):
		eng = FakeEngine({0: "one", 1: "two"})
		doc = self.apply(eng, _fail(), fallback_local=True)
		self.assertEqual(eng.calls, [[0, 1]])
		self.assertEqual(doc.text, "one\n\ntwo")
		ex = doc.metadata["extraction"]
		self.assertEqual((ex["fallback"], ex["model"], ex["ocr"], ex["empty_pages"]), ("local", "fake-local", True, 0))
		self.assertIn("provider is unreachable", ex["fallback_reason"])
		self.assertIn("used local OCR (fake-local)", doc.trace[-1]["note"])
		self.assertEqual(doc.metadata["page_offsets"], [[0, 1], [5, 2]])

	def test_provider_exception_triggers_and_is_sanitised(self):
		eng = FakeEngine({0: "x", 1: "y"})
		doc = self.apply(eng, RuntimeError("https://api.example/v1 {\"err\": 1} /srv/k.py"), fallback_local=True)
		reason = doc.metadata["extraction"]["fallback_reason"]
		for raw in ("https://", "{", "/srv/", ".py"):
			self.assertNotIn(raw, reason)
			self.assertNotIn(raw, doc.trace[-1]["note"])

	def test_provider_success_never_touches_local(self):
		eng = FakeEngine({0: "x"})
		doc = self.apply(eng, _ok(), page_texts=("",), fallback_local=True)
		self.assertEqual(eng.calls, [])
		self.assertNotIn("fallback", doc.metadata["extraction"])

	def test_only_todo_pages_go_local(self):
		eng = FakeEngine({1: "scan"})
		doc = self.apply(eng, _fail(), page_texts=("x" * 80, ""), fallback_local=True)
		self.assertEqual(eng.calls, [[1]])
		self.assertTrue(doc.text.endswith("scan"))

	def test_unavailable_engine_message_has_both_reasons(self):
		with self.assertRaises(ValueError) as cm:
			self.apply(FakeEngine(reason="local OCR engine (rapidocr-pdf) is not installed"), _fail(), fallback_local=True)
		msg = str(cm.exception)
		self.assertIn("OCR failed: ", msg)
		self.assertIn("Local fallback unavailable: ", msg)
		self.assertIn("not installed", msg)

	def test_engine_crash_is_plain_and_empty_output_fails(self):
		with self.assertRaises(ValueError) as cm:
			self.apply(FakeEngine(boom=True), _fail(), fallback_local=True)
		self.assertNotIn("/srv/", str(cm.exception))
		with self.assertRaisesRegex(ValueError, "found no text"):
			self.apply(FakeEngine({0: "  ", 1: ""}), _fail(), fallback_local=True)

	def test_partially_empty_pages_are_counted(self):
		doc = self.apply(FakeEngine({0: "ok"}), _fail(), fallback_local=True)
		self.assertEqual(doc.metadata["extraction"]["empty_pages"], 1)
		self.assertIn("1 of 2 pages had no text", doc.trace[-1]["note"])

	def test_blank_local_page_keeps_thin_text_layer(self):
		doc = self.apply(FakeEngine({1: "scan"}), _fail(), page_texts=("thin", ""), fallback_local=True)
		self.assertEqual(doc.text, "thin\n\nscan")
		self.assertEqual(doc.metadata["extraction"]["empty_pages"], 1)

	def test_always_strategy_and_page_cap_through_fallback(self):
		eng = FakeEngine({0: "a", 1: "b"})
		doc = self.apply(eng, _fail(), page_texts=("x" * 90,) * 3, strategy="always", max_pages=2, fallback_local=True)
		self.assertEqual(eng.calls, [[0, 1]])
		self.assertEqual(doc.text.split("\n\n")[:2], ["a", "b"])

	def test_page_limit_reason_is_specific(self):
		with self.assertRaisesRegex(ValueError, "too many pages"):
			lo.run_local_ocr("/f/a.pdf", list(range(lo.MAX_LOCAL_OCR_PAGES + 1)))

	def test_image_is_not_supported_locally(self):
		with self.assertRaisesRegex(ValueError, "PDF files only"):
			self.apply(lo.RapidOcrEngine(), _fail(), path="/f/a.png", page_texts=("",), fallback_local=True)

	def test_rapidocr_adapter_reasons(self):
		eng = lo.RapidOcrEngine()
		with patch.object(lo.importlib.util, "find_spec", return_value=None):
			self.assertIn("not installed", eng.unavailable_reason("/f/a.pdf"))
		with patch.object(lo.importlib.util, "find_spec", return_value=object()), \
				patch.object(lo.os.path, "getsize", return_value=lo.MAX_LOCAL_OCR_BYTES + 1):
			self.assertIn("too big", eng.unavailable_reason("/f/a.pdf"))
			with patch.object(lo.os.path, "getsize", return_value=10):
				self.assertIsNone(eng.unavailable_reason("/f/a.pdf"))

	def test_rapidocr_adapter_maps_zero_based_rows(self):
		fake = types.ModuleType("rapidocr_pdf")
		calls = {}

		class R:
			def __call__(self, path, force_ocr, page_num_list):
				calls.update(force=force_ocr, pages=page_num_list)
				return [[2, "--- Page 1 --- text", 0.9], [5, "other", 0.8]]

		fake.RapidOCRPDF = R
		with patch.dict("sys.modules", {"rapidocr_pdf": fake}):
			out = lo.RapidOcrEngine().ocr_pages("/f/a.pdf", [5, 2])
		self.assertEqual(out, {2: "--- Page 1 --- text", 5: "other"})
		self.assertEqual(calls, {"force": True, "pages": [2, 5]})


if __name__ == "__main__":
	unittest.main()
