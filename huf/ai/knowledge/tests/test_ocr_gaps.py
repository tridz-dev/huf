"""OCR gaps: vision fallback for providers without an OCR endpoint, default model lookup,
No Text honesty for empty extractions, and clean vision text."""

import os
import tempfile
import types
from unittest.mock import AsyncMock, patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.handlers import ocr_pipeline as op
from huf.ai.knowledge.lifecycle import reindex_on_edit


class TestCleanVisionText(IntegrationTestCase):
	def test_strips_preamble_markdown_and_fences(self):
		raw = "Here is the extracted text:\n\n```\n**INVOICE HUF-7391-ZEBRA**\n## Ship to\n*Marigold* Lane\n```\nLet me know if you need more."
		self.assertEqual(op.clean_vision_text(raw), "INVOICE HUF-7391-ZEBRA\nShip to\nMarigold Lane")

	def test_keeps_plain_text_and_numbers(self):
		self.assertEqual(op.clean_vision_text("Total 4,826.50\nQty 2 * 3 = 6"), "Total 4,826.50\nQty 2 * 3 = 6")


class TestEndpointDecision(IntegrationTestCase):
	def test_has_ocr_endpoint(self):
		self.assertFalse(op.has_ocr_endpoint("Google", "gemini/gemini-flash-latest"))
		self.assertFalse(op.has_ocr_endpoint("OpenAI", "gpt-5.4-mini"))
		self.assertFalse(op.has_ocr_endpoint("Anthropic", "claude-haiku-5-5"))
		self.assertTrue(op.has_ocr_endpoint("Mistral", "mistral/mistral-ocr-latest"))


class TestExtractForPipelineFallback(IntegrationTestCase):
	def _file(self):
		from frappe.utils import get_files_path

		fd, path = tempfile.mkstemp(suffix=".png", dir=get_files_path(is_private=1))
		os.write(fd, b"\x89PNG\r\n\x1a\n" + b"0" * 32)
		os.close(fd)
		self.addCleanup(os.remove, path)
		return path

	def _run(self, provider_name, model):
		ok = types.SimpleNamespace(
			success=True, text="Here is the text:\n**HELLO**", pages=[{"index": 0, "text": "Here is the text:\n**HELLO**"}],
			strategy="vision", model=model, file_hash=None, error="",
		)
		prov = types.SimpleNamespace(provider_name=provider_name)
		with patch("huf.ai.handlers.media._resolve_model_provider", return_value=(provider_name, prov, "k", model)), patch(
			"huf.ai.ocr_engine._process_with_ocr_endpoint", new=AsyncMock(side_effect=RuntimeError("invalid provider"))
		) as ep, patch("huf.ai.ocr_engine._process_with_vision_model", new=AsyncMock(return_value=ok)) as vis:
			res = op.extract_for_pipeline(self._file(), mode="ocr", model="x")
		return res, ep, vis

	def test_gemini_falls_back_to_vision(self):
		res, ep, vis = self._run("Google", "gemini-flash-latest")
		self.assertTrue(res.success, res.error)
		self.assertEqual(res.text, "HELLO")
		ep.assert_not_called()
		vis.assert_awaited()

	def test_mistral_uses_ocr_endpoint(self):
		res, ep, vis = self._run("Mistral", "mistral-ocr-latest")
		self.assertFalse(res.success)  # endpoint stub raises: proves the endpoint path was taken
		vis.assert_not_called()

	def test_no_model_is_clear_config_error(self):
		with patch.object(op, "default_pipeline_model", return_value=None):
			res = op.extract_for_pipeline(self._file(), mode="ocr")
		self.assertFalse(res.success)
		self.assertIn("No AI Model configured", res.error)


class TestDefaultModelLookup(IntegrationTestCase):
	def test_ocr_default_falls_back_to_vision_model(self):
		def fake(modality):
			return "vis-model" if modality == "Vision" else None

		with patch.object(op, "find_ocr_model", side_effect=fake):
			self.assertEqual(op.default_pipeline_model("ocr"), "vis-model")
			self.assertEqual(op.default_pipeline_model("vision"), "vis-model")


class TestNoTextHonesty(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_zero_chunks_is_skipped_no_text(self):
		src = frappe.get_doc(
			{"doctype": "Knowledge Source", "source_name": frappe.generate_hash(length=8), "knowledge_type": "sqlite_fts"}
		).insert(ignore_permissions=True)
		ki = frappe.get_doc(
			{"doctype": "Knowledge Input", "knowledge_source": src.name, "input_type": "Text", "text": "x"}
		)
		ki.flags.ignore_validate = True
		ki.insert(ignore_permissions=True)
		reindex_on_edit.save_indexed(ki, 0, 0, frappe.utils.now_datetime())
		row = frappe.db.get_value("Knowledge Input", ki.name, ["status", "skip_reason", "error_message"], as_dict=True)
		self.assertEqual(row.status, "Skipped")
		self.assertEqual(row.skip_reason, "No Text")
		self.assertIn("extract_ocr", row.error_message)

	def test_chunks_is_indexed(self):
		src = frappe.get_doc(
			{"doctype": "Knowledge Source", "source_name": frappe.generate_hash(length=8), "knowledge_type": "sqlite_fts"}
		).insert(ignore_permissions=True)
		ki = frappe.get_doc(
			{"doctype": "Knowledge Input", "knowledge_source": src.name, "input_type": "Text", "text": "x"}
		).insert(ignore_permissions=True)
		reindex_on_edit.save_indexed(ki, 3, 99, frappe.utils.now_datetime())
		self.assertEqual(frappe.db.get_value("Knowledge Input", ki.name, "status"), "Indexed")
