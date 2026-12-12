"""T0: adapter replay of payload shapes recorded from real Meta traffic via wa-relay.

The fixtures (``video_with_caption``, ``flows_status_change``, ``status_failed_131053_media``)
were produced by ``scripts/qa/wa_relay_sanitize.py``: structure and error codes are real,
every identifier and text is synthetic. No DB, no network, no clock.
"""

import copy
import json
import unittest

from huf.ai.whatsapp.tests.test_whatsapp_contract import (
	WhatsAppContractBase,
	load_body,
	make_request,
	sign,
	signed_request,
)

SENDER = "919876543210"


class TestRecordedReplay(WhatsAppContractBase):
	def test_video_with_caption_is_a_message_with_one_video_attachment(self):
		parsed = self.parse("video_with_caption.json")
		self.assertEqual(len(parsed.messages), 1)
		event = parsed.messages[0]
		self.assertEqual(event.kind, "message")
		self.assertEqual(event.sender_id, SENDER)
		self.assertEqual(event.message_text, "synthetic caption")
		self.assertEqual([(a.kind, a.mime_type) for a in event.attachments], [("video", "video/mp4")])
		self.assertTrue(event.attachments[0].file_id)
		self.assertEqual((parsed.statuses, parsed.template_updates), ((), ()))

	def test_video_url_is_not_kept_in_the_stored_payload(self):
		event = self.parse("video_with_caption.json").messages[0]
		self.assertNotIn("url", event.raw_payload["message"]["video"])

	def test_sender_phone_is_masked_in_stored_payload(self):
		event = self.parse("video_with_caption.json").messages[0]
		self.assertNotIn(SENDER, json.dumps(event.raw_payload["message"]))

	def test_flows_field_is_counted_ignored_not_an_error(self):
		parsed = self.parse("flows_status_change.json")
		self.assertEqual((parsed.messages, parsed.statuses, parsed.template_updates), ((), (), ()))
		self.assertEqual(parsed.ignored, 1)

	def test_failed_status_131053_keeps_error_code_for_the_status_hook(self):
		parsed = self.parse("status_failed_131053_media.json")
		self.assertEqual(len(parsed.statuses), 1)
		status = parsed.statuses[0]
		self.assertEqual(status["status"], "failed")
		self.assertEqual(status["errors"][0]["code"], 131053)
		self.assertTrue(status["id"].startswith("wamid."))

	def test_replayed_twice_gives_identical_result(self):
		first = self.parse("video_with_caption.json").messages[0]
		second = self.parse("video_with_caption.json").messages[0]
		self.assertEqual(first.provider_event_id, second.provider_event_id)
		self.assertEqual(first.message_text, second.message_text)

	def test_every_recorded_fixture_verifies_and_parses_without_raising(self):
		for name in ("video_with_caption.json", "flows_status_change.json", "status_failed_131053_media.json"):
			request = signed_request(name)
			self.assertTrue(self.adapter.verify_inbound(request), name)
			self.adapter.parse_payload(request)

	def test_bad_and_tampered_signatures_are_rejected(self):
		body = load_body("video_with_caption.json")
		self.assertFalse(self.adapter.verify_inbound(make_request(body, secret="wrong-secret")))
		self.assertFalse(self.adapter.verify_inbound(make_request(body, signature="sha256=" + "0" * 64)))
		self.assertFalse(self.adapter.verify_inbound(make_request(body, secret=None)))
		good = sign(body)
		self.assertFalse(self.adapter.verify_inbound(make_request(body + b" ", signature=good)))

	def _with_value(self, name, mutate):
		doc = json.loads(load_body(name))
		mutate(doc["entry"][0]["changes"][0]["value"])
		return make_request(json.dumps(doc).encode())

	def test_empty_contacts_still_parses_with_no_display_name(self):
		request = self._with_value("video_with_caption.json", lambda v: v.update(contacts=[]))
		event = self.adapter.parse_payload(request).messages[0]
		self.assertEqual(event.sender_id, SENDER)
		self.assertFalse(event.display_name)

	def test_missing_contacts_key_still_parses(self):
		request = self._with_value("video_with_caption.json", lambda v: v.pop("contacts"))
		self.assertEqual(len(self.adapter.parse_payload(request).messages), 1)

	def test_unknown_message_type_does_not_raise(self):
		def mutate(v):
			v["messages"][0]["type"] = "hologram"
			v["messages"][0]["hologram"] = {"id": "1"}

		parsed = self.adapter.parse_payload(self._with_value("video_with_caption.json", mutate))
		self.assertEqual(len(parsed.messages) + parsed.ignored, 1)

	def test_empty_entry_list_is_a_noop(self):
		doc = copy.deepcopy(json.loads(load_body("video_with_caption.json")))
		doc["entry"] = []
		parsed = self.adapter.parse_payload(make_request(json.dumps(doc).encode()))
		self.assertEqual((parsed.messages, parsed.statuses, parsed.template_updates), ((), (), ()))

	def test_message_and_status_in_one_value_are_both_returned(self):
		msg = json.loads(load_body("video_with_caption.json"))
		status = json.loads(load_body("status_failed_131053_media.json"))
		msg["entry"][0]["changes"][0]["value"]["statuses"] = status["entry"][0]["changes"][0]["value"]["statuses"]
		parsed = self.adapter.parse_payload(make_request(json.dumps(msg).encode()))
		self.assertEqual((len(parsed.messages), len(parsed.statuses)), (1, 1))


if __name__ == "__main__":
	unittest.main()
