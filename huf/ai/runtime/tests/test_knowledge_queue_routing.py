"""Knowledge / OCR / ingestion jobs go through the queue router (T0, no bench DB needed)."""

import pathlib
import re
import unittest
from unittest.mock import MagicMock, patch

import frappe

from huf.ai.runtime import queues as q

ROOT = pathlib.Path(__file__).resolve().parents[3]

# Files whose background jobs must be routed (no direct frappe.enqueue).
ROUTED_FILES = [
	"ai/knowledge/bulk_api.py",
	"ai/knowledge/bulk_recovery.py",
	"ai/knowledge/bulk_runner.py",
	"ai/knowledge/bulk_sources_api.py",
	"ai/knowledge/api/problems.py",
	"ai/knowledge/ingestion/direct.py",
	"ai/knowledge/lifecycle/reindex_on_edit.py",
	"ai/handlers/ocr_local.py",
	"huf/doctype/knowledge_input/knowledge_input.py",
	"huf/doctype/knowledge_source/knowledge_source.py",
	"huf/doctype/memory_record/memory_record.py",
]


class _Conf(dict):
	pass


def _capture(conf, call, workers=True):
	"""Run ``call`` with a patched conf and return the frappe.enqueue mock."""
	with patch.object(q.frappe, "conf", _Conf(conf), create=True), \
		patch.object(q.frappe, "log_error"), \
		patch.object(q.frappe, "enqueue") as enq, \
		patch.object(q, "_queue_has_workers", return_value=workers):
		call()
	return enq


class TestNoDirectEnqueue(unittest.TestCase):
	def test_routed_files_do_not_call_frappe_enqueue(self):
		pattern = re.compile(r"frappe\.enqueue\(|from frappe\.utils\.background_jobs import enqueue\b")
		for rel in ROUTED_FILES:
			self.assertIsNone(pattern.search((ROOT / rel).read_text()), rel)


class TestDefaultsUnchanged(unittest.TestCase):
	def test_default_kinds(self):
		self.assertEqual(q.DEFAULT_QUEUE_MAP[q.KIND_KNOWLEDGE], "default")
		self.assertEqual(q.DEFAULT_QUEUE_MAP[q.KIND_OCR], "default")

	def test_ocr_default_queue_and_timeout(self):
		from huf.ai.handlers import ocr_local

		doc = MagicMock()
		doc.name = "FILE-1"
		with patch("huf.ai.ocr_engine._mime_type_and_extension", return_value=("application/pdf", "pdf")):
			enq = _capture({}, lambda: ocr_local.process_file_upload(doc, None))
		enq.assert_called_once_with(
			ocr_local.extract_document_sync, queue="default", file_id="FILE-1", force_refresh=False, timeout=300
		)

	def test_bulk_first_slice_default_long_1500(self):
		from huf.ai.knowledge import bulk_api

		enq = _capture({}, lambda: bulk_api.enqueue_first_slice("ING-1", [{"a": 1}]))
		args, kw = enq.call_args
		self.assertEqual(args[0], bulk_api.run_ingestion)
		self.assertEqual((kw["queue"], kw["timeout"]), ("long", 1500))
		self.assertTrue(kw["deduplicate"] and kw["enqueue_after_commit"])
		self.assertEqual(kw["slice"], 0)

	def test_bulk_recovery_default_long(self):
		from huf.ai.knowledge import bulk_recovery

		enq = _capture({}, lambda: bulk_recovery._reschedule_first_slice("ING-1"))
		self.assertEqual((enq.call_args.kwargs["queue"], enq.call_args.kwargs["timeout"]), ("long", 1500))


class TestMappedRouting(unittest.TestCase):
	CONF = {"huf_queue_map": {"knowledge": {"queue": "huf-knowledge", "timeout": 1800}, "ocr": "huf-ocr"}}

	def test_bulk_slice_follows_knowledge_map_with_timeout_floor(self):
		from huf.ai.knowledge import bulk_api

		enq = _capture(self.CONF, lambda: bulk_api.enqueue_first_slice("ING-1", []))
		self.assertEqual((enq.call_args.kwargs["queue"], enq.call_args.kwargs["timeout"]), ("huf-knowledge", 1800))

	def test_ocr_follows_ocr_map_not_knowledge(self):
		from huf.ai.handlers import ocr_local

		doc = MagicMock()
		doc.name = "FILE-1"
		with patch("huf.ai.ocr_engine._mime_type_and_extension", return_value=("image/png", "png")):
			enq = _capture(self.CONF, lambda: ocr_local.process_file_upload(doc, None))
		self.assertEqual((enq.call_args.kwargs["queue"], enq.call_args.kwargs["timeout"]), ("huf-ocr", 300))

	def test_agent_run_kinds_untouched_by_knowledge_map(self):
		with patch.object(q.frappe, "conf", _Conf(self.CONF), create=True):
			self.assertEqual(q.resolve_queue(q.KIND_AGENT_RUN_INTERACTIVE), ("default", None))
			self.assertEqual(q.resolve_queue(q.KIND_AGENT_RUN_BACKGROUND), ("default", None))

	def test_no_workers_non_strict_falls_back_to_legacy_long(self):
		from huf.ai.knowledge import bulk_api

		enq = _capture(self.CONF, lambda: bulk_api.enqueue_first_slice("ING-1", []), workers=False)
		self.assertEqual((enq.call_args.kwargs["queue"], enq.call_args.kwargs["timeout"]), ("long", 1500))


class TestStrictMode(unittest.TestCase):
	CONF = {"huf_queue_map": {"knowledge": "huf-knowledge", "ocr": "huf-ocr"}, "huf_queue_strict": 1}

	def test_strict_without_workers_throws_for_ingestion(self):
		from huf.ai.knowledge import bulk_api

		with patch.object(q.frappe, "throw", side_effect=frappe.ValidationError("no worker")):
			with self.assertRaises(frappe.ValidationError):
				_capture(self.CONF, lambda: bulk_api.enqueue_first_slice("ING-1", []), workers=False)

	def test_strict_without_workers_does_not_fail_file_upload(self):
		from huf.ai.handlers import ocr_local

		doc = MagicMock()
		doc.name = "FILE-1"
		with patch("huf.ai.ocr_engine._mime_type_and_extension", return_value=("application/pdf", "pdf")), \
			patch.object(q.frappe, "throw", side_effect=frappe.ValidationError("no worker")), \
			patch.object(ocr_local.frappe, "log_error") as log:
			enq = _capture(self.CONF, lambda: ocr_local.process_file_upload(doc, None), workers=False)
		enq.assert_not_called()
		log.assert_called_once()

	def test_strict_with_workers_routes(self):
		from huf.ai.knowledge import bulk_api

		enq = _capture(self.CONF, lambda: bulk_api.enqueue_first_slice("ING-1", []), workers=True)
		self.assertEqual(enq.call_args.kwargs["queue"], "huf-knowledge")
