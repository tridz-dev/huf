from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from huf.ai.agent import chat


def _agent():
	doc = MagicMock()
	data = {"allow_file_upload": 1, "max_upload_size_mb": 25, "model": "m", "enable_ocr": 0}
	doc.get.side_effect = lambda k, d=None: data.get(k, d)
	return doc


class TestVisionGate(IntegrationTestCase):
	def _validate(self, modalities, filename="a.png"):
		with patch.object(chat.frappe, "get_doc", return_value=_agent()), patch.object(
			chat.frappe.db, "get_value", return_value=modalities
		), patch.object(chat, "_resolve_effective_model", return_value=None), patch.object(
			chat, "assert_agent_access", MagicMock()
		):
			return chat._validate_web_file_upload("ag", filename, b"x", model_override=None)

	def test_declared_vision_allowed(self):
		self.assertIsNone(self._validate("Text,Vision")[1])

	def test_unknown_modalities_allowed_for_image(self):
		self.assertIsNone(self._validate("")[1])
		self.assertIsNone(self._validate(None, "doc.pdf")[1])

	def test_declared_text_only_still_blocked(self):
		err = self._validate("Text")[1]
		self.assertEqual(err["error"], "This model does not support file analysis.")

	def test_unknown_modalities_non_image_still_blocked(self):
		self.assertIsNotNone(self._validate("", "archive.zip")[1])
