"""T0: ocr_engine.extract_document routing and fallback chain with every external
call faked (provider resolution, File doc, vision model, OCR endpoint). No DB, no network, no LLM."""

import asyncio
import os
import shutil
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from huf.ai import ocr_engine as oe

ER = oe.ExtractionResult


def _ok(strategy, text="TEXT", model="m"):
	return ER(success=True, text=text, pages=[{"index": 0, "text": text}], strategy=strategy, model=model)


def _fail(strategy, err="boom"):
	return ER(success=False, error=err, strategy=strategy)


class Base(unittest.TestCase):
	provider = "openai"

	def setUp(self):
		self.root = tempfile.mkdtemp()
		self.addCleanup(shutil.rmtree, self.root, True)
		self.vision = AsyncMock(return_value=_ok("vision", "V"))
		self.endpoint = AsyncMock(return_value=_ok("ocr", "O"))
		self.local = MagicMock(return_value=_ok("local", "L"))
		self.resolved = []

		def resolve(model, agent_provider, label):
			self.resolved.append(model)
			prov = types.SimpleNamespace(provider_name=self.provider)
			return agent_provider, prov, "key", model or ""

		self.patches = [
			patch("huf.ai.handlers.media._resolve_model_provider", side_effect=resolve),
			patch.object(oe, "_process_with_vision_model", self.vision),
			patch.object(oe, "_process_with_ocr_endpoint", self.endpoint),
			patch.object(oe, "_extract_local", self.local),
			patch.object(oe, "_log_error"),
			patch.object(oe, "write_file_cache"),  # real one stamps frappe.utils.now(), which needs a site timezone (DB)
			patch("frappe.utils.get_files_path", return_value=self.root),
			patch("huf.ai.providers.litellm._normalize_model_name", side_effect=lambda m, p: m),
		]
		self.log_error = None
		for p in self.patches:
			m = p.start()
			if getattr(p, "attribute", "") == "_log_error":
				self.log_error = m
			self.addCleanup(p.stop)

	def make_file(self, name="a.png", data=b"\x89PNG....", perm=True, inside=True):
		path = os.path.join(self.root if inside else tempfile.mkdtemp(), name)
		with open(path, "wb") as f:
			f.write(data)
		if not inside:
			self.addCleanup(shutil.rmtree, os.path.dirname(path), True)
		doc = types.SimpleNamespace(
			name="FILE-1", file_name=name, file_type=None, is_private=0,
			has_permission=lambda perm_type: perm, get_full_path=lambda: path,
			db_set=lambda *a, **k: None,
		)
		doc.get = lambda key, default=None: getattr(doc, key, default)  # Document.get, used by the OCR file cache
		p = patch.object(oe, "_resolve_file_doc", return_value=doc)
		p.start()
		self.addCleanup(p.stop)
		return path

	def run_extract(self, **kw):
		agent = types.SimpleNamespace(provider="OpenAI", name="ag", model="gpt")
		kw.setdefault("file_id", "FILE-1")
		kw.setdefault("create_message", False)
		return asyncio.run(oe.extract_document(agent, **kw))


class TestGuards(Base):
	def test_permission_denied(self):
		self.make_file(perm=False)
		res = self.run_extract()
		self.assertFalse(res.success)
		self.assertIn("permission", res.error)
		self.vision.assert_not_called()

	def test_path_outside_files_dir(self):
		self.make_file(inside=False)
		res = self.run_extract()
		self.assertFalse(res.success)
		self.assertIn("outside the allowed files directory", res.error)
		self.vision.assert_not_called()

	def test_file_missing_on_disk(self):
		path = self.make_file()
		os.remove(path)
		res = self.run_extract()
		self.assertIn("File not found on disk", res.error)

	def test_file_unresolvable(self):
		with patch.object(oe, "_resolve_file_doc", side_effect=ValueError("Either file_id or file_url is required")):
			res = self.run_extract()
		self.assertFalse(res.success)
		self.assertIn("required", res.error)

	def test_model_resolution_error_returned_not_raised(self):
		with patch("huf.ai.handlers.media._resolve_model_provider", side_effect=ValueError("no key")):
			res = self.run_extract()
		self.assertEqual((res.success, res.error), (False, "no key"))

	def test_no_default_model_clear_error(self):
		self.provider = "ollama"
		self.make_file("a.png")
		res = self.run_extract()
		self.assertFalse(res.success)
		self.assertIn("No default model", res.error)
		self.assertIn("model parameter", res.error)
		self.assertEqual(res.strategy, "vision")
		self.assertTrue(res.file_hash)


class TestRouting(Base):
	def test_image_uses_default_vision_model_and_enriches(self):
		self.make_file("a.png")
		res = self.run_extract()
		self.assertTrue(res.success)
		self.assertEqual(self.vision.await_args.args[1], "gpt-5.4-mini")
		self.assertEqual(self.vision.await_args.args[2], "key")
		self.assertEqual((res.file_id, res.file_name), ("FILE-1", "a.png"))
		self.assertEqual(len(res.file_hash), 64)

	def test_explicit_model_wins(self):
		self.make_file("a.png")
		self.run_extract(model="custom/vision-x")
		self.assertEqual(self.vision.await_args.args[1], "custom/vision-x")
		self.assertEqual(self.resolved, ["custom/vision-x"])

	def test_mistral_pdf_uses_ocr_endpoint_with_pages(self):
		self.provider = "mistral"
		self.make_file("a.pdf", b"%PDF-1.4 x")
		res = self.run_extract(pages="1,2", include_images=True)
		self.assertTrue(res.success)
		args = self.endpoint.await_args.args
		self.assertEqual(args[1], "mistral/mistral-ocr-latest")
		self.assertEqual(args[4:], ("1,2", True))
		self.vision.assert_not_called()

	def test_octet_stream_with_pdf_magic_rerouted_to_pdf(self):
		self.provider = "mistral"
		self.make_file("upload.bin", b"%PDF-1.7 x")
		self.run_extract()
		self.endpoint.assert_awaited()

	def test_ollama_pdf_goes_local_pdf(self):
		self.provider = "ollama"
		self.make_file("a.pdf", b"%PDF-1.4 x")
		res = self.run_extract()
		self.assertTrue(res.success)
		self.local.assert_called_once()
		self.assertEqual(self.local.call_args.args[1], "application/pdf")

	def test_docx_local(self):
		self.make_file("a.docx", b"PK")
		res = self.run_extract()
		self.assertEqual(res.text, "L")
		self.vision.assert_not_called()


class TestFallbackChain(Base):
	def test_ocr_endpoint_failure_falls_back_to_local_pdf(self):
		self.provider = "mistral"
		self.endpoint.return_value = _fail("ocr")
		self.make_file("a.pdf", b"%PDF-1.4 x")
		res = self.run_extract()
		self.assertTrue(res.success)
		self.assertEqual(res.text, "L")
		self.vision.assert_not_called()

	def test_pdf_vision_failure_falls_back_to_local_pdf(self):
		self.provider = "google"
		self.vision.return_value = _fail("vision")
		self.make_file("a.pdf", b"%PDF-1.4 x")
		res = self.run_extract()
		self.assertTrue(res.success)
		self.assertEqual(self.local.call_args.args[1], "application/pdf")

	def test_pdf_all_fail_returns_local_error(self):
		self.provider = "google"
		self.vision.return_value = _fail("vision")
		self.local.return_value = _fail("local", "Local extraction failed: x")
		self.make_file("a.pdf", b"%PDF-1.4 x")
		res = self.run_extract()
		self.assertFalse(res.success)
		self.assertIn("Local extraction failed", res.error)
		self.assertEqual(res.file_id, "FILE-1")

	def test_failed_local_docx_falls_back_to_vision(self):
		self.local.return_value = _fail("local", "corrupt")
		self.make_file("a.docx", b"not a zip")
		res = self.run_extract()
		self.assertTrue(res.success)
		self.assertEqual(res.text, "V")
		self.assertEqual(self.vision.await_args.args[1], "gpt-5.4-mini")

	def test_large_file_skips_vision_fallback(self):
		self.local.return_value = _fail("local", "corrupt")
		self.make_file("a.docx", b"x")
		with patch("os.path.getsize", return_value=oe._MAX_BASE64_FILE_SIZE + 1):
			res = self.run_extract()
		self.assertFalse(res.success)
		self.assertEqual(res.error, "corrupt")
		self.vision.assert_not_called()

	def test_exactly_25mb_still_falls_back(self):
		self.local.return_value = _fail("local", "corrupt")
		self.make_file("a.docx", b"x")
		with patch("os.path.getsize", return_value=oe._MAX_BASE64_FILE_SIZE):
			res = self.run_extract()
		self.assertTrue(res.success)

	def test_vision_fallback_failure_returns_vision_error(self):
		self.local.return_value = _fail("local", "corrupt")
		self.vision.return_value = _fail("vision", "Vision model error: 429")
		self.make_file("a.docx", b"x")
		res = self.run_extract()
		self.assertFalse(res.success)
		self.assertIn("429", res.error)

	def test_no_vision_fallback_when_provider_has_no_vision_default(self):
		self.provider = "ollama"
		self.local.return_value = _fail("local", "corrupt")
		self.make_file("a.docx", b"x")
		res = self.run_extract()
		self.assertFalse(res.success)
		self.assertEqual(res.error, "corrupt")
		self.vision.assert_not_called()

	def test_failed_image_does_not_loop(self):
		self.vision.return_value = _fail("vision", "bad")
		self.make_file("a.png")
		res = self.run_extract()
		self.assertFalse(res.success)
		self.assertEqual(self.vision.await_count, 1)


class TestMessageCreation(Base):
	def test_create_message_false_emits_nothing(self):
		self.make_file("a.png")
		with patch.object(oe.frappe, "get_doc") as gd, patch.object(oe.frappe, "db", MagicMock()) as db:
			self.run_extract(create_message=False, conversation_id="C1")
		gd.assert_not_called()
		db.sql.assert_not_called()

	def test_no_conversation_emits_nothing(self):
		self.make_file("a.png")
		with patch.object(oe.frappe, "get_doc") as gd, patch.object(oe.frappe, "db", MagicMock()):
			self.run_extract(create_message=True, conversation_id=None)
		gd.assert_not_called()

	def test_message_created_with_next_index(self):
		self.make_file("a.png")
		db = MagicMock()
		msg = MagicMock(name="msgdoc", content="c")
		msg.name = "MSG-1"
		with patch.object(oe.frappe, "get_doc", MagicMock(return_value=msg)) as gd, \
				patch.object(oe.frappe, "session", types.SimpleNamespace(user="Guest")), \
				patch.object(oe.frappe, "db", db), patch.object(oe.frappe, "publish_realtime", MagicMock()), \
				patch.object(oe, "commit_if_background"):
			db.sql.side_effect = [[types.SimpleNamespace(last_index=4)], None]
			res = self.run_extract(create_message=True, conversation_id="C1", agent_run_id="R1")
		self.assertTrue(res.success)
		self.assertIsNotNone(gd.call_args, self.log_error.call_args_list)
		payload = gd.call_args.args[0]
		self.assertEqual(payload["conversation_index"], 5)
		self.assertEqual(payload["agent_run"], "R1")
		self.assertIn("a.png", payload["content"])
		msg.insert.assert_called_once_with(ignore_permissions=True)


class TestExtractLocalReal(unittest.TestCase):
	def test_corrupt_docx_returns_failure_not_exception(self):
		fd, path = tempfile.mkstemp(suffix=".docx")
		os.write(fd, b"definitely not a zip")
		os.close(fd)
		self.addCleanup(os.remove, path)
		res = oe._extract_local(
			path, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
		self.assertFalse(res.success)
		self.assertIn("Local extraction failed", res.error)
		self.assertEqual(res.file_name, os.path.basename(path))

	@unittest.skipUnless(getattr(oe.frappe.local, "site", None), "needs bound site (T1)")
	def test_plain_text_succeeds(self):
		fd, path = tempfile.mkstemp(suffix=".txt")
		os.write(fd, b"hello world")
		os.close(fd)
		self.addCleanup(os.remove, path)
		res = oe._extract_local(path, "text/plain")
		self.assertTrue(res.success)
		self.assertIn("hello world", res.text)
