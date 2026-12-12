"""T0 (mocked DB): pins the current OCR model selection and fallback config paths so a later change
shows up as a deliberate diff. No DB, no network, no LLM."""

import types
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.handlers import ocr_pipeline as op
from huf.ai.knowledge.ingestion import ocr as ko


def _row(name, provider="P", model_name=None, modalities="Text,OCR"):
	return frappe._dict(name=name, model_name=model_name or name, provider=provider, modalities=modalities)


def _providers(keys):
	"""frappe.get_doc stand-in: AI Provider docs whose get_password returns keys[name]."""
	def get_doc(doctype, name):
		d = MagicMock()
		d.get_password.return_value = keys.get(name)
		return d
	return get_doc


class TestKnowledgeFindOcrModel(unittest.TestCase):
	def find(self, rows, keys):
		with patch.object(ko.frappe, "get_all", MagicMock(return_value=rows)) as ga, \
				patch.object(ko.frappe, "get_doc", _providers(keys)):
			out = ko.find_ocr_model()
		return out, ga

	def test_skips_no_provider_and_no_key_picks_oldest_keyed(self):
		rows = [_row("a", provider=None), _row("b", "NoKey"), _row("c", "K1"), _row("d", "K2")]
		out, ga = self.find(rows, {"K1": "k", "K2": "k"})
		self.assertEqual(out["name"], "c")
		self.assertEqual(ga.call_args.kwargs["order_by"], "creation asc")

	def test_none_when_nothing_usable(self):
		self.assertIsNone(self.find([_row("a", "NoKey")], {})[0])
		self.assertIsNone(self.find([], {})[0])

	def test_provider_lookup_error_skipped(self):
		rows = [_row("a", "Boom"), _row("b", "K")]
		def get_doc(dt, name):
			if name == "Boom":
				raise RuntimeError("missing")
			return _providers({"K": "k"})(dt, name)
		with patch.object(ko.frappe, "get_all", MagicMock(return_value=rows)), patch.object(ko.frappe, "get_doc", get_doc):
			self.assertEqual(ko.find_ocr_model()["name"], "b")

	def test_like_prefilter_then_exact_token_match(self):
		_, ga = self.find([], {})
		self.assertEqual(ga.call_args.kwargs["filters"], {"modalities": ["like", "%OCR%"]})
		rows = [_row("a", modalities="Docr"), _row("b", modalities="Text, ocr ,Vision"), _row("c", modalities="OCR")]
		out, _ = self.find(rows, {"P": "k"})
		self.assertEqual(out["name"], "b")  # 'Docr' is not an OCR model
		self.assertIsNone(self.find([_row("a", modalities="Docr")], {"P": "k"})[0])


class TestOcrFileText(unittest.TestCase):
	def _run(self, file_url, result, model=True):
		found = {"name": "M", "model_name": "m", "provider": "P"} if model else None
		seen = {}

		async def fake_extract(**kw):
			seen.update(kw)
			return result

		with patch.object(ko, "find_ocr_model", MagicMock(return_value=found)), \
				patch("huf.ai.ocr_engine.extract_document", fake_extract), \
				patch.object(ko.frappe, "log_error", MagicMock()) as le:
			return ko.ocr_file_text(file_url), seen, le

	def test_no_model_returns_empty(self):
		self.assertEqual(self._run("/files/a.pdf", None, model=False)[0], "")

	def test_url_vs_name(self):
		ok = types.SimpleNamespace(success=True, text="T", error="")
		text, seen, _ = self._run("/files/a.pdf", ok)
		self.assertEqual((text, seen["file_url"], seen["file_id"]), ("T", "/files/a.pdf", None))
		self.assertFalse(seen["create_message"])
		text, seen, _ = self._run("abc123", ok)
		self.assertEqual((seen["file_url"], seen["file_id"]), (None, "abc123"))

	def test_failure_logged_and_empty(self):
		bad = types.SimpleNamespace(success=False, text="", error="x" * 900)
		text, _, le = self._run("/files/a.pdf", bad)
		self.assertEqual(text, "")
		self.assertEqual(le.call_args.kwargs["title"], "Knowledge OCR fallback")
		self.assertEqual(len(le.call_args.kwargs["message"]), 500)

	def test_success_with_empty_text(self):
		for t in ("", None):
			ok = types.SimpleNamespace(success=True, text=t, error="")
			self.assertEqual(self._run("/files/a.pdf", ok)[0], "")


class TestApplyOcrFallback(unittest.TestCase):
	def _apply(self, text, file_type, name, ocr_text="OCR TEXT", metadata=None):
		ex = types.SimpleNamespace(text=text, metadata=metadata)
		with patch.object(ko, "ocr_file_text", MagicMock(return_value=ocr_text)) as m:
			out = ko.apply_ocr_fallback(ex, "/files/x", file_type, name)
		return out, m

	def test_text_layer_untouched(self):
		out, m = self._apply("real text", "pdf", "a.pdf")
		self.assertEqual(out.text, "real text")
		m.assert_not_called()

	def test_non_pdf_untouched(self):
		out, m = self._apply("", "docx", "a.docx")
		self.assertEqual(out.text, "")
		m.assert_not_called()

	def test_pdf_detection_variants(self):
		for ft, name in (("pdf", "x"), (".pdf", "x"), ("application/pdf", "x"), ("PDF", "x"), (None, "SCAN.PDF"), ("", "a.Pdf")):
			out, m = self._apply("  ", ft, name)
			m.assert_called_once()
			self.assertEqual(out.text, "OCR TEXT", (ft, name))

	def test_metadata_merged_not_replaced(self):
		out, _ = self._apply("", "pdf", "a.pdf", metadata={"pages": 3})
		self.assertEqual(out.metadata["pages"], 3)
		self.assertTrue(out.metadata["ocr"])

	def test_empty_ocr_result_leaves_extraction_empty(self):
		out, _ = self._apply("", "pdf", "a.pdf", ocr_text="")
		self.assertEqual(out.text, "")
		self.assertFalse((out.metadata or {}).get("ocr"))


class TestPipelineModelOrder(unittest.TestCase):
	def _default(self, mode, rows_by_modality, keyed):
		def get_all(doctype, filters=None, **kw):
			mod = filters["modalities"][1].strip("%")
			return [frappe._dict(name=n, modalities=mod) for n in rows_by_modality.get(mod, [])]
		with patch.object(op.frappe, "get_all", get_all), patch.object(op, "_has_key", lambda n: n in keyed):
			return op.default_pipeline_model(mode)

	def test_ocr_mode_prefers_ocr_then_vision(self):
		rows = {"OCR": ["ocr1"], "Vision": ["vis1"]}
		self.assertEqual(self._default("ocr", rows, {"ocr1", "vis1"}), "ocr1")
		self.assertEqual(self._default("ocr", {"Vision": ["vis1"]}, {"vis1"}), "vis1")

	def test_like_hit_with_other_token_is_skipped(self):
		def get_all(doctype, filters=None, **kw):
			return [frappe._dict(name="d", modalities="Docr"), frappe._dict(name="g", modalities="Text, ocr")]
		with patch.object(op.frappe, "get_all", get_all), patch.object(op, "_has_key", lambda n: True):
			self.assertEqual(op.find_ocr_model("OCR"), "g")
		with patch.object(op.frappe, "get_all", lambda *a, **k: [frappe._dict(name="d", modalities="Docr")]):
			self.assertIsNone(op.find_ocr_model("OCR"))

	def test_vision_mode_only_vision(self):
		self.assertEqual(self._default("vision", {"OCR": ["ocr1"], "Vision": ["v"]}, {"ocr1", "v"}), "v")
		self.assertIsNone(self._default("vision", {"OCR": ["ocr1"]}, {"ocr1"}))

	def test_keyed_model_preferred_over_older_unkeyed(self):
		self.assertEqual(self._default("ocr", {"OCR": ["old", "new"]}, {"new"}), "new")

	def test_unkeyed_only_still_returned_to_surface_key_error_later(self):
		self.assertEqual(self._default("ocr", {"OCR": ["old"]}, set()), "old")

	def test_none_and_clear_error_text(self):
		self.assertIsNone(self._default("ocr", {}, set()))
		with patch.object(op, "validate_pipeline_file", MagicMock(return_value="/f")), \
				patch.object(op, "default_pipeline_model", MagicMock(return_value=None)):
			res = op.extract_for_pipeline("/f", mode="ocr")
		self.assertFalse(res.success)
		self.assertIn("OCR or Vision", res.error)
		with patch.object(op, "validate_pipeline_file", MagicMock(return_value="/f")), \
				patch.object(op, "default_pipeline_model", MagicMock(return_value=None)):
			res = op.extract_for_pipeline("/f", mode="vision")
		self.assertNotIn("OCR or Vision", res.error)


class TestHasOcrEndpoint(unittest.TestCase):
	def test_matrix(self):
		for prov, model in (("Mistral", "x"), ("azure", "x"), ("Other", "mistral/foo"), ("Other", "azure_ai/foo"),
				("Other", "vendor/my-OCR-v2")):
			self.assertTrue(op.has_ocr_endpoint(prov, model), (prov, model))
		for prov, model in (("Google", "gemini/gemini-flash-latest"), ("OpenAI", "gpt-5.4-mini"),
				("Anthropic", "claude-haiku-5-5"), ("", ""), (None, None)):
			self.assertFalse(op.has_ocr_endpoint(prov, model), (prov, model))

	def test_ocr_must_be_a_name_token_not_a_substring(self):
		self.assertFalse(op.has_ocr_endpoint("Other", "vendor/docrypt-vision"))
		self.assertTrue(op.has_ocr_endpoint("Other", "vendor/my-ocr"))
