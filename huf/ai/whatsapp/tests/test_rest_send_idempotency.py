# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""A REST reply honours ``idempotency_key``: a retry never reaches Meta twice (real fake Graph server)."""

from __future__ import annotations

import json

import frappe

from huf.ai.channels import reply_api
from huf.ai.whatsapp.tests.test_whatsapp_fake_graph import FakeGraphCase
from huf.api.idempotency import IdempotencyConflictError


class TestRestReplyIdempotency(FakeGraphCase):
	MODE = "direct"

	def setUp(self):
		super().setUp()
		self._inbound(self.direct_gateway)
		self.conv = frappe.get_all("Channel Conversation", {"gateway": self.direct_gateway.name}, pluck="name")[0]

	def _posts(self):
		return len(self.server.requests_to("POST", "/messages"))

	def test_retry_with_the_same_key_sends_one_message(self):
		first = reply_api.send_reply(self.conv, text="hello", idempotency_key="k-retry")
		second = reply_api.send_reply(self.conv, text="hello", idempotency_key="k-retry")
		self.assertEqual(first["status"], "sent", first)
		self.assertEqual(self._posts(), 1)
		self.assertTrue(second["idempotent_replay"])
		self.assertEqual(second["message_id"], first["message_id"])
		self.assertEqual(self.server.sent[-1]["text"]["body"], "hello")

	def test_same_key_with_another_body_is_a_conflict_and_sends_nothing(self):
		reply_api.send_reply(self.conv, text="hello", idempotency_key="k-conflict")
		with self.assertRaises(IdempotencyConflictError) as err:
			reply_api.send_reply(self.conv, text="something else", idempotency_key="k-conflict")
		self.assertEqual(err.exception.http_status_code, 409)
		self.assertEqual(self._posts(), 1)

	def test_without_a_key_every_call_sends(self):
		reply_api.send_reply(self.conv, text="hello")
		reply_api.send_reply(self.conv, text="hello")
		self.assertEqual(self._posts(), 2)

	def test_different_keys_send_separately(self):
		reply_api.send_reply(self.conv, text="hello", idempotency_key="k-a")
		reply_api.send_reply(self.conv, text="hello", idempotency_key="k-b")
		self.assertEqual(self._posts(), 2)

	def test_a_refused_reply_releases_the_key_so_a_corrected_retry_can_send(self):
		refused = reply_api.send_reply(self.conv, text="  ", idempotency_key="k-empty")
		self.assertEqual(refused["error"], "text_required")
		self.assertEqual(self._posts(), 0)
		self.assertEqual(frappe.db.count("WhatsApp Send Key", {"action": "send_reply"}), 0)  # released: nothing left pending
		sent = reply_api.send_reply(self.conv, text="now with text", idempotency_key="k-empty")
		self.assertEqual(sent["status"], "sent", sent)
		self.assertEqual(self._posts(), 1)

	def test_the_claim_is_a_durable_send_key_row_with_the_request_hash(self):
		reply_api.send_reply(self.conv, text="hello", idempotency_key="k-table")
		rows = frappe.get_all("WhatsApp Send Key", {"action": "send_reply"}, ["status", "request_hash", "result", "action"])
		self.assertEqual(len(rows), 1)
		self.assertEqual((rows[0].status, rows[0].action), ("Sent", "send_reply"))
		self.assertEqual(len(rows[0].request_hash), 64)
		self.assertEqual(json.loads(rows[0].result)["status"], "sent")
