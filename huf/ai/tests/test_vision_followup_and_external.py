"""Vision F2 (images on follow-up turns) and F3 (external http image URLs)."""

from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from huf.ai.conversation_manager import ConversationManager
from huf.ai.providers import litellm as lp

PART = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}


def _resp(status=200, ctype="image/png", body=b"\x89PNGdata", headers=None):
	r = MagicMock()
	r.status_code = status
	r.headers = {"Content-Type": ctype, **(headers or {})}
	r.iter_content.return_value = [body]
	return r


class TestHistoryImageRehydration(IntegrationTestCase):
	def test_prior_user_image_is_reattached(self):
		hist = [
			{"role": "user", "content": "what is this?", "_image_files": [{"file_id": "F1", "is_image": 1}]},
			{"role": "assistant", "content": "a dog"},
			{"role": "user", "content": "what colour was it?"},
		]
		with patch.object(lp, "_file_dict_to_data_image_url", return_value=PART):
			out = lp._format_conversation_history(hist)
		self.assertEqual(out[0]["content"], [{"type": "text", "text": "what is this?"}, PART])
		self.assertNotIn("_image_files", out[0])
		self.assertEqual(out[2]["content"], "what colour was it?")

	def test_history_images_capped_newest_first(self):
		hist = [
			{"role": "user", "content": f"m{i}", "_image_files": [{"file_id": f"F{i}", "is_image": 1}]}
			for i in range(lp.HISTORY_IMAGE_MAX_COUNT + 2)
		]
		with patch.object(lp, "_file_dict_to_data_image_url", return_value=PART):
			out = lp._format_conversation_history(hist)
		with_img = [i for i, m in enumerate(out) if isinstance(m["content"], list)]
		self.assertEqual(len(with_img), lp.HISTORY_IMAGE_MAX_COUNT)
		self.assertEqual(with_img[0], 2)  # the two oldest dropped

	def test_manager_maps_image_files_to_user_messages(self):
		cm = ConversationManager.__new__(ConversationManager)
		rows = [
			{"name": "F1", "file_url": "/private/files/a.png", "file_name": "a.png", "attached_to_name": "M1"},
			{"name": "F2", "file_url": "/private/files/b.pdf", "file_name": "b.pdf", "attached_to_name": "M1"},
		]
		with patch("huf.ai.conversation_manager.frappe.get_all", return_value=rows):
			out = cm._image_files_by_message([{"name": "M1", "role": "user"}])
		self.assertEqual([f["file_id"] for f in out["M1"]], ["F1"])


class TestExternalImageUrl(IntegrationTestCase):
	FILES = [{"file_url": "https://example.com/dog.png", "filename": "dog.png", "is_image": 1}]

	def test_external_image_is_fetched_and_embedded(self):
		with patch("huf.ai.http_handler._http_request", return_value=_resp()):
			content = lp._append_context_images_to_user_content("describe", self.FILES)
		self.assertTrue(content[-1]["image_url"]["url"].startswith("data:image/png;base64,"))

	def test_blocked_url_reports_missing_attachment(self):
		with patch("huf.ai.http_handler._http_request", side_effect=ValueError("private address")):
			content = lp._append_context_images_to_user_content("describe", self.FILES)
		self.assertEqual(content[-1]["type"], "text")
		self.assertIn("Attachment not available", content[-1]["text"])
		self.assertIn("private address", content[-1]["text"])

	def test_non_image_response_rejected(self):
		with patch("huf.ai.http_handler._http_request", return_value=_resp(ctype="text/html")):
			content = lp._append_context_images_to_user_content("describe", self.FILES)
		self.assertIn("not an image", content[-1]["text"])

	def test_redirect_followed_through_guard(self):
		calls = []

		def fake(method, url, **kw):
			calls.append(url)
			if len(calls) == 1:
				return _resp(302, headers={"Location": "https://cdn.example.com/x.png"})
			return _resp()

		with patch("huf.ai.http_handler._http_request", side_effect=fake):
			content = lp._append_context_images_to_user_content("d", self.FILES)
		self.assertEqual(calls[1], "https://cdn.example.com/x.png")
		self.assertEqual(content[-1]["type"], "image_url")
