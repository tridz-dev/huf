"""OCR/vision stages on a live bench: registry, source persistence, extractor guard, permissions."""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai import ocr_engine
from huf.ai.knowledge.extractors import TextExtractor
from huf.ai.knowledge.pipeline.runner import resolve_stages, source_pipeline_hash


def _source():
	return frappe.get_doc(
		{"doctype": "Knowledge Source", "source_name": frappe.generate_hash(length=8), "knowledge_type": "sqlite_fts"}
	).insert(ignore_permissions=True)


class TestOcrStagesIntegration(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_stages_registered_and_hash_changes(self):
		s = _source()
		before = s.pipeline_version
		s.append(
			"pipeline_stages",
			{"stage": "extract_ocr", "phase": "extract", "enabled": 1, "on_error": "fail", "config": '{"strategy": "always"}'},
		)
		s.save(ignore_permissions=True)
		self.assertNotEqual(before, s.pipeline_version)
		self.assertEqual(s.pipeline_version, source_pipeline_hash(s))

	def test_invalid_strategy_rejected(self):
		s = _source()
		s.append(
			"pipeline_stages",
			{"stage": "extract_ocr", "phase": "extract", "enabled": 1, "on_error": "fail", "config": '{"strategy": "x"}'},
		)
		with self.assertRaises(Exception):
			s.save(ignore_permissions=True)

	def test_wrong_phase_rejected(self):
		with self.assertRaises(ValueError):
			resolve_stages([{"stage": "extract_vision", "phase": "enrich", "idx": 1}])

	def test_image_without_stage_is_clear_error(self):
		with self.assertRaises(ValueError):
			TextExtractor.get_extractor(".png").extract("/nope.png")

	def test_pdf_extractor_unchanged(self):
		self.assertEqual(type(TextExtractor.get_extractor("pdf")).__name__, "PDFExtractor")

	def test_find_ocr_model(self):
		self.assertIsNone(ocr_engine.find_ocr_model("NoSuchModality"))

	def test_pipeline_file_validation_blocks_outside_path(self):
		with self.assertRaises(ValueError):
			ocr_engine.validate_pipeline_file("/etc/passwd")

	def test_extract_for_pipeline_no_model_returns_failure(self):
		res = ocr_engine.extract_for_pipeline("/etc/passwd", mode="ocr")
		self.assertFalse(res.success)
