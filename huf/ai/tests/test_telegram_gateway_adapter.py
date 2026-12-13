"""Focused fixtures for the Telegram Bot API adapter."""

from __future__ import annotations

import json
import unittest

from huf.ai.gateway_adapters import GatewayInboundRequest, GatewayReply, assert_adapter_conforms
from huf.ai.gateway_adapters.telegram import WEBHOOK_SECRET_HEADER, TelegramGatewayAdapter


class FakeResponse:
	def __init__(self, body):
		self.body = body
		self.raised = False

	def raise_for_status(self):
		self.raised = True

	def json(self):
		return self.body


class TestTelegramGatewayAdapter(unittest.TestCase):
	def setUp(self):
		self.calls = []
		self.adapter = TelegramGatewayAdapter(
			{"token": "123:ABC", "webhook_secret": "shh"},
			http_post=self._post,
		)

	def _post(self, url, *, json_data, timeout):
		self.calls.append({"url": url, "json_data": json_data, "timeout": timeout})
		return FakeResponse({"ok": True, "result": {"message_id": 42}})

	@staticmethod
	def request(payload, secret="shh"):
		headers = {WEBHOOK_SECRET_HEADER: secret} if secret else {}
		return GatewayInboundRequest(json.dumps(payload).encode(), headers=headers)

	def message_payload(self, **overrides):
		payload = {
			"update_id": 555,
			"message": {
				"message_id": 10,
				"chat": {"id": 999, "type": "private"},
				"from": {"id": 111},
				"text": "hello bot",
			},
		}
		payload.update(overrides)
		return payload

	def test_verification_is_fail_closed_on_configured_secret(self):
		valid = self.request(self.message_payload())
		self.assertTrue(self.adapter.verify_inbound(valid))
		self.assertFalse(self.adapter.verify_inbound(self.request(self.message_payload(), secret="wrong")))
		self.assertFalse(self.adapter.verify_inbound(self.request(self.message_payload(), secret=None)))

	def test_verification_accepts_when_no_secret_configured(self):
		open_adapter = TelegramGatewayAdapter({"token": "123:ABC"}, http_post=self._post)
		self.assertTrue(open_adapter.verify_inbound(self.request(self.message_payload(), secret=None)))

	def test_missing_required_token_raises(self):
		with self.assertRaisesRegex(ValueError, "token"):
			TelegramGatewayAdapter({})

	def test_normalizes_private_message(self):
		event = self.adapter.normalize_inbound(self.request(self.message_payload()))
		self.assertEqual(event.provider_event_id, "555")
		self.assertEqual(event.sender_id, "111")
		self.assertEqual(event.conversation_id, "999")
		self.assertEqual(event.message_text, "hello bot")
		self.assertEqual(event.thread_id, "10")
		self.assertFalse(event.is_room)
		self.assertFalse(event.mentioned)

	def test_normalizes_group_message_with_bot_command_as_mentioned(self):
		payload = self.message_payload(
			message={
				"message_id": 11,
				"chat": {"id": -1001, "type": "supergroup"},
				"from": {"id": 222},
				"text": "/start",
				"entities": [{"type": "bot_command", "offset": 0, "length": 6}],
			}
		)
		event = self.adapter.normalize_inbound(self.request(payload))
		self.assertTrue(event.is_room)
		self.assertTrue(event.mentioned)

	def test_normalize_captures_username_as_display_name(self):
		payload = self.message_payload(
			message={
				"message_id": 12,
				"chat": {"id": 999, "type": "private"},
				"from": {"id": 111, "username": "janedoe", "first_name": "Jane"},
				"text": "hi",
			}
		)
		event = self.adapter.normalize_inbound(self.request(payload))
		self.assertEqual(event.display_name, "@janedoe")

	def test_normalize_falls_back_to_first_name_without_username(self):
		payload = self.message_payload(
			message={
				"message_id": 13,
				"chat": {"id": 999, "type": "private"},
				"from": {"id": 111, "first_name": "Jane"},
				"text": "hi",
			}
		)
		event = self.adapter.normalize_inbound(self.request(payload))
		self.assertEqual(event.display_name, "Jane")

	def test_normalize_display_name_defaults_to_empty_string(self):
		event = self.adapter.normalize_inbound(self.request(self.message_payload()))
		self.assertEqual(event.display_name, "")

	def test_normalize_rejects_unverified_request(self):
		with self.assertRaises(ValueError):
			self.adapter.normalize_inbound(self.request(self.message_payload(), secret="wrong"))

	def test_normalize_rejects_missing_identifiers(self):
		payload = self.message_payload(message={"message_id": 1, "chat": {}, "from": {}, "text": "hi"})
		with self.assertRaises(ValueError):
			self.adapter.normalize_inbound(self.request(payload))

	def test_send_reply_calls_send_message_with_bot_token(self):
		delivery = self.adapter.send_reply(GatewayReply("999", "hi there", reply_to_provider_message_id="10"))
		self.assertEqual(delivery.provider_message_id, "42")
		self.assertEqual(self.calls, [{
			"url": "https://api.telegram.org/bot123:ABC/sendMessage",
			"json_data": {"chat_id": "999", "text": "hi there", "reply_to_message_id": 10},
			"timeout": 10,
		}])

	def test_adapter_conforms_with_verified_webhook_fixture(self):
		event = assert_adapter_conforms(
			self.adapter,
			self.request(self.message_payload()),
			GatewayReply("999", "hi there"),
		)
		self.assertEqual(event.message_text, "hello bot")

	def test_outbound_errors_are_not_silently_accepted(self):
		self.adapter._http_post = lambda *args, **kwargs: FakeResponse(
			{"ok": False, "description": "bot was blocked by the user"}
		)
		with self.assertRaisesRegex(ValueError, "blocked"):
			self.adapter.send_reply(GatewayReply("999", "hi there"))

	def test_normalize_extracts_photo_attachment_with_file_id(self):
		"""GW-30 acceptance: a synthetic Telegram photo update produces a
		NormalizedGatewayEvent whose attachments field carries the file_id."""
		adapter = TelegramGatewayAdapter(
			{"token": "123:ABC", "webhook_secret": "shh"},
			http_post=self._post,
			download_attachments=False,
		)
		payload = self.message_payload(
			message={
				"message_id": 20,
				"chat": {"id": 999, "type": "private"},
				"from": {"id": 111},
				"caption": "look at this",
				"photo": [
					{"file_id": "small123", "file_size": 100},
					{"file_id": "large456", "file_size": 5000},
				],
			}
		)
		event = adapter.normalize_inbound(self.request(payload))
		self.assertEqual(len(event.attachments), 1)
		attachment = event.attachments[0]
		self.assertEqual(attachment.kind, "photo")
		self.assertEqual(attachment.file_id, "large456")
		self.assertIsNone(attachment.frappe_file)

	def test_normalize_without_media_has_no_attachments(self):
		event = self.adapter.normalize_inbound(self.request(self.message_payload()))
		self.assertEqual(event.attachments, ())

	def test_download_attachment_saves_to_frappe_file_and_references_it(self):
		"""GW-31 acceptance: a mocked Telegram file-download response results
		in a File doctype record referenced from the attachment."""
		import sys
		import types
		from unittest.mock import MagicMock

		fake_file_doc = MagicMock()
		fake_file_doc.file_url = "/private/files/photo.jpg"

		fake_frappe = types.ModuleType("frappe")
		fake_frappe.get_doc = MagicMock(return_value=fake_file_doc)
		sys.modules["frappe"] = fake_frappe

		responses = {
			"getFile": FakeGetFileResponse({"ok": True, "result": {"file_path": "photos/file_1.jpg"}}),
			"download": FakeDownloadResponse(b"binary-jpeg-bytes"),
		}

		def fake_get(url, **kwargs):
			if "getFile" in url:
				return responses["getFile"]
			return responses["download"]

		adapter = TelegramGatewayAdapter(
			{"token": "123:ABC", "webhook_secret": "shh"},
			http_post=self._post,
			http_get=fake_get,
		)
		payload = self.message_payload(
			message={
				"message_id": 21,
				"chat": {"id": 999, "type": "private"},
				"from": {"id": 111},
				"photo": [{"file_id": "large456", "file_size": 5000}],
			}
		)
		try:
			event = adapter.normalize_inbound(self.request(payload))
		finally:
			sys.modules.pop("frappe", None)

		self.assertEqual(len(event.attachments), 1)
		attachment = event.attachments[0]
		self.assertEqual(attachment.file_id, "large456")
		self.assertEqual(attachment.frappe_file, "/private/files/photo.jpg")
		fake_frappe.get_doc.assert_called_once()
		saved_doc_dict = fake_frappe.get_doc.call_args.args[0]
		self.assertEqual(saved_doc_dict["doctype"], "File")
		self.assertEqual(saved_doc_dict["content"], b"binary-jpeg-bytes")


class FakeGetFileResponse:
	def __init__(self, body):
		self._body = body

	def raise_for_status(self):
		pass

	def json(self):
		return self._body


class FakeDownloadResponse:
	def __init__(self, content: bytes):
		self.content = content

	def raise_for_status(self):
		pass
