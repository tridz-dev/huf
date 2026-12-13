"""T0: upload gate matrix for huf.ai.agent.chat._validate_web_file_upload and _vision_allowed.
Everything external is faked; no DB, no network, no LLM. Documents current behaviour."""

import unittest
from unittest.mock import MagicMock, patch

from huf.ai.agent import chat

MB = 1024 * 1024
BLOCKED = "This model does not support file analysis."


def _agent(**over):
	data = {"allow_file_upload": 1, "max_upload_size_mb": 25, "model": "m", "enable_ocr": 0}
	data.update(over)
	doc = MagicMock()
	doc.get.side_effect = lambda k, d=None: data.get(k, d)
	return doc


class Gate(unittest.TestCase):
	def validate(self, modalities="Vision", filename="a.png", data=b"x", model_override=None, resolve=None, **agent):
		db = MagicMock()
		db.get_value.return_value = modalities
		resolver = MagicMock(return_value=None) if resolve is None else resolve
		with patch.object(chat.frappe, "get_doc", MagicMock(return_value=_agent(**agent))), \
				patch.object(chat.frappe, "db", db), \
				patch.object(chat, "assert_agent_access", MagicMock()), \
				patch.object(chat, "_resolve_effective_model", resolver):
			return chat._validate_web_file_upload("ag", filename, data, model_override=model_override)

	def assertAllowed(self, *a, **k):
		doc, err = self.validate(*a, **k)
		self.assertIsNone(err, err)
		self.assertIsNotNone(doc)

	def assertBlocked(self, *a, msg=BLOCKED, **k):
		doc, err = self.validate(*a, **k)
		self.assertIsNone(doc)
		self.assertEqual(err["success"], False)
		self.assertEqual(err["error"], msg)


class TestModalityMatrix(Gate):
	def test_extensions_allowed_with_vision(self):
		for name in ("a.png", "a.jpg", "a.jpeg", "a.gif", "a.webp", "a.pdf", "A.PNG", "B.JPG", "C.PDF", "x.WebP"):
			self.assertAllowed("Text,Vision", name)

	def test_unsupported_image_formats_blocked_even_with_vision(self):
		for name in ("a.svg", "a.heic", "a.bmp", "a.tiff", "a.tif", "a.zip", "noext"):
			self.assertBlocked("Vision", name)

	def test_zip_unknown_modalities_blocked(self):
		self.assertBlocked("", "a.zip")

	def test_text_only_blocked_for_images_and_pdf(self):
		self.assertBlocked("Text", "a.png")
		self.assertBlocked("Text", "a.pdf")

	def test_docx_needs_ocr_enabled_and_modality(self):
		# docx/xlsx are extracted locally now, so the OCR gate is exercised with a non-extractable type
		self.assertBlocked("Vision", "n.bin", enable_ocr=1)  # enable_ocr without OCR modality
		self.assertBlocked("Text,OCR", "n.bin", enable_ocr=0)  # OCR modality without enable_ocr
		self.assertAllowed("Text,OCR", "n.bin", enable_ocr=1)
		self.assertAllowed("OCR", "n.bin", enable_ocr=1)

	def test_local_extractable_allowed_without_ocr_or_vision(self):
		for name in ("n.docx", "n.xlsx", "n.pptx", "n.txt", "n.csv"):
			self.assertAllowed("Text", name, enable_ocr=0)

	def test_ocr_allows_any_extension(self):
		self.assertAllowed("OCR", "a.zip", enable_ocr=1)

	def test_modality_whitespace_and_empty_tokens(self):
		self.assertAllowed(" Text , Vision ,", "a.png")

	def test_ocr_substring_is_not_a_modality(self):
		self.assertBlocked("Docr", "n.bin", enable_ocr=1)

	def test_none_modalities_treated_as_unknown(self):
		self.assertAllowed(None, "a.png")
		self.assertBlocked(None, "n.bin")


class TestVisionAllowed(unittest.TestCase):
	def test_truth_table(self):
		self.assertTrue(chat._vision_allowed("m", {"Vision"}))
		self.assertTrue(chat._vision_allowed("m", {"Text", "Vision"}))
		self.assertFalse(chat._vision_allowed("m", {"Text"}))
		self.assertFalse(chat._vision_allowed("m", {"OCR"}))

	def test_empty_allowed_with_warning(self):
		with patch.object(chat, "logger") as lg:
			self.assertTrue(chat._vision_allowed("gpt-x", set()))
		lg.warning.assert_called_once()
		self.assertIn("gpt-x", lg.warning.call_args.args[0])

	def test_no_warning_when_declared(self):
		with patch.object(chat, "logger") as lg:
			chat._vision_allowed("m", {"Vision"})
			chat._vision_allowed("m", {"Text"})
		lg.warning.assert_not_called()


class TestSizeAndSwitches(Gate):
	def test_boundary_25mb(self):
		self.assertAllowed("Vision", data=b"x" * (25 * MB))
		doc, err = self.validate("Vision", data=b"x" * (25 * MB + 1))
		self.assertIsNone(doc)
		self.assertIn("25 MB", err["error"])

	def test_hard_cap_even_when_setting_is_larger(self):
		doc, err = self.validate("Vision", data=b"x" * (30 * MB), max_upload_size_mb=100)
		self.assertIn("25 MB", err["error"])

	def test_smaller_setting_honoured(self):
		doc, err = self.validate("Vision", data=b"x" * (2 * MB + 1), max_upload_size_mb=2)
		self.assertIn("2 MB", err["error"])
		self.assertAllowed("Vision", data=b"x" * (2 * MB), max_upload_size_mb=2)

	def test_zero_or_none_falls_back_to_25(self):
		for v in (0, None):
			self.assertAllowed("Vision", data=b"x" * (24 * MB), max_upload_size_mb=v)
			doc, err = self.validate("Vision", data=b"x" * (26 * MB), max_upload_size_mb=v)
			self.assertIn("25 MB", err["error"])

	def test_uploads_disabled(self):
		doc, err = self.validate("Vision", allow_file_upload=0)
		self.assertIsNone(doc)
		self.assertIn("disabled", err["error"])

	def test_disabled_checked_before_size(self):
		doc, err = self.validate("Vision", data=b"x" * (30 * MB), allow_file_upload=0)
		self.assertIn("disabled", err["error"])

	def test_no_model_configured(self):
		self.assertBlocked("Vision", msg="No model configured for this agent.", model=None)

	def test_override_supplies_model_and_modalities_lookup(self):
		db = MagicMock()
		db.get_value.return_value = "Vision"
		with patch.object(chat.frappe, "get_doc", MagicMock(return_value=_agent(model=None))), \
				patch.object(chat.frappe, "db", db), patch.object(chat, "_resolve_effective_model", MagicMock()), \
				patch.object(chat, "assert_agent_access", MagicMock()):
			doc, err = chat._validate_web_file_upload("ag", "a.png", b"x", model_override="other")
		self.assertIsNone(err)
		self.assertEqual(db.get_value.call_args.args[:2], ("AI Model", "other"))

	def test_invalid_override_returns_error(self):
		import frappe

		bad = MagicMock(side_effect=frappe.ValidationError("Model 'zz' is not available"))
		doc, err = self.validate("Vision", model_override="zz", resolve=bad)
		self.assertIsNone(doc)
		self.assertIn("zz", err["error"])

	def test_agent_required(self):
		import frappe

		with self.assertRaises(frappe.ValidationError):
			chat._validate_web_file_upload("", "a.png", b"x")


class TestAudio(Gate):
	def test_audio_bypasses_modality_gate(self):
		with patch.object(chat.audio_service, "resolve_stt_config", MagicMock(return_value=object())):
			self.assertAllowed("Text", "voice.mp3")

	def test_audio_without_stt_blocked(self):
		with patch.object(chat.audio_service, "resolve_stt_config", MagicMock(side_effect=ValueError("none"))):
			self.assertBlocked("Vision", "voice.mp3", msg="This agent has no transcription model configured for audio files.")
