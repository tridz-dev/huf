"""T0: pure decisions in huf.ai.ocr_engine. No DB, no network, no LLM."""

import os
import tempfile
import unittest

from huf.ai import ocr_engine as oe


class TestDetermineStrategy(unittest.TestCase):
	def test_images_always_vision(self):
		for p in ("google", "mistral", "openai", "", "ollama"):
			self.assertEqual(oe._determine_strategy("image/png", "png", p), "vision")
		self.assertEqual(oe._determine_strategy("application/octet-stream", "webp", "x"), "vision")

	def test_pdf_by_provider(self):
		for p in ("google", "gemini", "vertex_ai", "anthropic", "openai"):
			self.assertEqual(oe._determine_strategy("application/pdf", "pdf", p), "vision", p)
		for p in ("mistral", "azure"):
			self.assertEqual(oe._determine_strategy("application/pdf", "pdf", p), "ocr", p)
		for p in ("ollama", "groq", ""):
			self.assertEqual(oe._determine_strategy("application/pdf", "pdf", p), "local_pdf", p)

	def test_pdf_by_extension_only(self):
		self.assertEqual(oe._determine_strategy("application/octet-stream", "pdf", "mistral"), "ocr")

	def test_provider_case_insensitive(self):
		self.assertEqual(oe._determine_strategy("application/pdf", "pdf", "Mistral"), "ocr")
		self.assertEqual(oe._determine_strategy("application/pdf", "pdf", "GOOGLE"), "vision")

	def test_office_and_text_local(self):
		for ext in ("docx", "xlsx", "pptx", "txt", "md", "html", "htm"):
			self.assertEqual(oe._determine_strategy("application/octet-stream", ext, "openai"), "local", ext)

	def test_texty_unknowns_local(self):
		for mime, ext in (("text/csv", "csv"), ("application/json", "json"), ("application/xml", "xml"),
				("application/octet-stream", "log"), ("text/x-whatever", "")):
			self.assertEqual(oe._determine_strategy(mime, ext, "openai"), "local", (mime, ext))

	def test_binary_unknowns_fall_through_to_vision(self):
		# Documents current behaviour: the upload gate blocks these earlier.
		for mime, ext in (("application/zip", "zip"), ("application/octet-stream", "bin"),
				("application/octet-stream", "")):
			self.assertEqual(oe._determine_strategy(mime, ext, "openai"), "vision", (mime, ext))


class TestMimeAndExtension(unittest.TestCase):
	def test_jpg_normalised(self):
		self.assertEqual(oe._mime_type_and_extension("/x/a.jpg"), ("image/jpeg", "jpg"))
		self.assertEqual(oe._mime_type_and_extension("/x/a.JPG")[1], "jpg")

	def test_file_type_image_jpg_canonicalised(self):
		self.assertEqual(oe._mime_type_and_extension("/x/noext", "image/jpg")[0], "image/jpeg")

	def test_extension_recovered_from_mime(self):
		mime, ext = oe._mime_type_and_extension("/x/noext", "image/png")
		self.assertEqual((mime, ext), ("image/png", "png"))

	def test_frappe_style_file_type_name(self):
		mime, _ext = oe._mime_type_and_extension("/x/noext", "PNG")
		self.assertEqual(mime, "image/png")

	def test_octet_stream_file_type_ignored(self):
		self.assertEqual(oe._mime_type_and_extension("/x/noext", "application/octet-stream"),
			("application/octet-stream", oe._mime_type_and_extension("/x/noext")[1]))

	def test_unknown_everything(self):
		mime, ext = oe._mime_type_and_extension("/x/blob.zzzqq")
		self.assertEqual((mime, ext), ("application/octet-stream", "zzzqq"))


class TestPdfByContent(unittest.TestCase):
	def _tmp(self, data, suffix):
		fd, path = tempfile.mkstemp(suffix=suffix)
		os.write(fd, data)
		os.close(fd)
		self.addCleanup(os.remove, path)
		return path

	def test_magic_bytes_wrong_extension(self):
		self.assertTrue(oe._is_pdf_by_content(self._tmp(b"%PDF-1.7\n...", ".bin")))

	def test_not_pdf(self):
		self.assertFalse(oe._is_pdf_by_content(self._tmp(b"PK\x03\x04", ".pdf")))

	def test_empty_and_missing(self):
		self.assertFalse(oe._is_pdf_by_content(self._tmp(b"", ".pdf")))
		self.assertFalse(oe._is_pdf_by_content("/nonexistent/zzz.pdf"))


class TestDefaultModel(unittest.TestCase):
	def test_table(self):
		self.assertEqual(oe._default_model("mistral", "ocr"), "mistral/mistral-ocr-latest")
		self.assertEqual(oe._default_model("azure", "ocr"), "azure_ai/ocr")
		self.assertEqual(oe._default_model("Google", "vision"), "gemini/gemini-flash-latest")
		self.assertEqual(oe._default_model("anthropic", "vision"), "claude-haiku-5-5")

	def test_none_cases(self):
		self.assertIsNone(oe._default_model("ollama", "vision"))
		self.assertIsNone(oe._default_model("ollama", "ocr"))
		self.assertIsNone(oe._default_model("openai", "ocr"))
		self.assertIsNone(oe._default_model("openai", "local"))
		self.assertIsNone(oe._default_model("", "vision"))

	def test_every_strategy_vision_provider_has_model(self):
		for p in ("google", "gemini", "vertex_ai", "anthropic", "openai"):
			self.assertTrue(oe._default_model(p, "vision"), p)
		for p in ("mistral", "azure"):
			self.assertTrue(oe._default_model(p, "ocr"), p)


class TestMessageAndHash(unittest.TestCase):
	def test_short_not_truncated(self):
		msg = oe._build_agent_message_content("a.png", "hello", "vision", "m")
		self.assertIn("hello", msg)
		self.assertNotIn("truncated", msg)
		self.assertIn("a.png", msg)

	def test_truncated_at_limit(self):
		text = "x" * (oe._MAX_MESSAGE_TEXT_LENGTH + 10)
		msg = oe._build_agent_message_content("a.png", text, "vision", "m")
		self.assertIn("truncated", msg)
		self.assertIn(str(len(text)), msg)
		self.assertNotIn("x" * (oe._MAX_MESSAGE_TEXT_LENGTH + 1), msg)

	def test_exact_limit_not_truncated(self):
		msg = oe._build_agent_message_content("a", "y" * oe._MAX_MESSAGE_TEXT_LENGTH, "vision", "m")
		self.assertNotIn("truncated", msg)

	def test_file_hash_deterministic(self):
		fd, path = tempfile.mkstemp()
		os.write(fd, b"abc")
		os.close(fd)
		self.addCleanup(os.remove, path)
		expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
		self.assertEqual(oe._file_hash(path), expected)
		self.assertEqual(oe._file_hash(path), oe._file_hash(path))
		self.assertEqual(oe._file_hash(path, "md5"), "900150983cd24fb0d6963f7d28e17f72")


class TestIsImagePdf(unittest.TestCase):
	def test_flags(self):
		self.assertTrue(oe._is_image("application/octet-stream", "tif"))
		self.assertFalse(oe._is_image("application/pdf", "pdf"))
		self.assertTrue(oe._is_pdf("application/pdf", ""))
		self.assertTrue(oe._is_pdf("x/y", "pdf"))
		self.assertFalse(oe._is_pdf("image/png", "png"))
