"""T0: the Telegram transport of a failure notice, against recorded Bot API responses (no network)."""

import unittest
from types import SimpleNamespace

from huf.ai.gateway_adapters.telegram_client import TelegramApiError, TelegramBotClient
from huf.ai.gateway_adapters.telegram_outbound import MODE_HTML, MODE_PLAIN, TelegramSender

TOKEN = "123456:ABC-secret-token"

OK = {"ok": True, "result": {"message_id": 501, "chat": {"id": 555}}}
BLOCKED = {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
FLOOD = {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 3", "parameters": {"retry_after": 3}}
LONG_FLOOD = {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 120", "parameters": {"retry_after": 120}}
PARSE = {"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities: Can't find end of the entity"}
TOO_LONG = {"ok": False, "error_code": 400, "description": "Bad Request: message is too long"}


class FakeHttp:
	"""Scripted responses; records every request body."""

	def __init__(self, *script):
		self.script = list(script)
		self.calls = []

	def __call__(self, url, json_data=None, data=None, files=None, timeout=None):
		self.calls.append((url, json_data))
		item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
		if isinstance(item, BaseException):
			raise item
		return SimpleNamespace(status_code=item.get("error_code", 200), json=lambda i=item: i, text="")


def _sender(http, parse_mode=MODE_HTML, sleeps=None):
	client = TelegramBotClient(TOKEN, http_post=http, sleep=(sleeps.append if sleeps is not None else (lambda s: None)))
	return TelegramSender(client, parse_mode=parse_mode)


class TestNoticeTransport(unittest.TestCase):
	def test_ok_returns_the_message_id_and_targets_the_sender_chat(self):
		http = FakeHttp(OK)
		out = _sender(http).send_text("555", "Sorry, something went wrong. Please try again. (GEV-1)")
		self.assertEqual(out[0]["message_id"], 501)
		(url, body), = http.calls
		self.assertTrue(url.endswith("/sendMessage"))
		self.assertEqual(body["chat_id"], "555")
		self.assertNotIn("reply_parameters", body)
		self.assertNotIn("reply_to_message_id", body)
		self.assertNotIn("message_thread_id", body)

	def test_blocked_by_user_raises_a_typed_error_once_without_retry_and_without_the_token(self):
		http = FakeHttp(BLOCKED)
		with self.assertRaises(TelegramApiError) as cm:
			_sender(http).send_text("555", "Sorry")
		self.assertEqual(len(http.calls), 1)
		self.assertEqual(cm.exception.error_code, 403)
		self.assertNotIn(TOKEN, str(cm.exception))
		self.assertNotIn(TOKEN, cm.exception.operator_message)

	def test_short_flood_wait_is_retried_in_client_then_succeeds(self):
		http, sleeps = FakeHttp(FLOOD, OK), []
		out = _sender(http, sleeps=sleeps).send_text("555", "Sorry")
		self.assertEqual(out[0]["message_id"], 501)
		self.assertEqual(sleeps, [3])
		self.assertEqual(len(http.calls), 2)

	def test_long_flood_wait_is_not_slept_through_and_surfaces_rate_limited(self):
		http, sleeps = FakeHttp(LONG_FLOOD), []
		with self.assertRaises(TelegramApiError) as cm:
			_sender(http, sleeps=sleeps).send_text("555", "Sorry")
		self.assertEqual(sleeps, [])
		self.assertEqual(len(http.calls), 1)
		self.assertEqual(cm.exception.code, "rate_limited")
		self.assertEqual(cm.exception.retry_after, 120)

	def test_flood_wait_that_keeps_coming_gives_up_after_one_retry(self):
		http, sleeps = FakeHttp(FLOOD), []
		with self.assertRaises(TelegramApiError):
			_sender(http, sleeps=sleeps).send_text("555", "Sorry")
		self.assertEqual(len(http.calls), 2)

	def test_custom_text_with_markup_characters_is_delivered_in_html_mode(self):
		text = "Down for _maintenance_ * [back soon] `now` <b> & done"
		http = FakeHttp(OK)
		_sender(http).send_text("555", text)
		sent = http.calls[0][1]["text"]
		self.assertNotIn("<b>", sent.replace("&lt;b&gt;", ""))  # a literal <b> is escaped, never live markup
		self.assertIn("&lt;b&gt;", sent)
		self.assertIn("maintenance", sent)

	def test_parse_entities_rejection_is_resent_as_plain_text(self):
		http = FakeHttp(PARSE, OK)
		out = _sender(http).send_text("555", "Down for _now_ [x](")
		self.assertEqual(out[0]["message_id"], 501)
		first, second = (c[1] for c in http.calls)
		self.assertIn("parse_mode", first)
		self.assertNotIn("parse_mode", second)

	def test_plain_mode_never_sets_parse_mode(self):
		http = FakeHttp(OK)
		_sender(http, parse_mode=MODE_PLAIN).send_text("555", "a _ * [ ` b")
		self.assertNotIn("parse_mode", http.calls[0][1])
		self.assertEqual(http.calls[0][1]["text"], "a _ * [ ` b")

	def test_text_over_the_limit_is_split_into_messages_within_4096(self):
		http = FakeHttp(OK)
		_sender(http, parse_mode=MODE_PLAIN).send_text("555", "word " * 2000)
		self.assertGreater(len(http.calls), 1)
		for _, body in http.calls:
			self.assertLessEqual(len(body["text"]), 4096)

	def test_transport_runtime_error_becomes_a_redacted_typed_error(self):
		http = FakeHttp(RuntimeError(f"boom https://api.telegram.org/bot{TOKEN}/sendMessage"))
		with self.assertRaises(TelegramApiError) as cm:
			_sender(http).send_text("555", "Sorry")
		self.assertNotIn(TOKEN, str(cm.exception))
		self.assertEqual(cm.exception.error_code, 599)

	def test_topic_thread_is_passed_only_when_given(self):
		http = FakeHttp(OK)
		_sender(http).send_text("555", "Sorry", thread_id="77")
		self.assertEqual(http.calls[0][1]["message_thread_id"], 77)

	def test_empty_text_is_rejected_before_any_request(self):
		http = FakeHttp(OK)
		with self.assertRaises(ValueError):
			_sender(http).send_text("555", "")
		self.assertEqual(http.calls, [])


if __name__ == "__main__":
	unittest.main()
