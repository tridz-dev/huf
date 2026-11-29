# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""F7: BSUID-safe sender identity; user_changed_user_id / user_changed_number update the sender mapping (G4, G5)."""

import json
import unittest
from unittest.mock import patch

from huf.ai import gateway_service as gs
from huf.ai.gateway_adapters.types import GatewayInboundRequest
from huf.ai.gateway_adapters.whatsapp import WhatsAppGatewayAdapter
from huf.ai.whatsapp import sender_identity as si

CREDS = {"phone_number_id": "106540352242922", "access_token": "t", "webhook_verify_token": "v", "app_secret": "s"}
PHONE, OLD_PHONE = "919876543210", "919000000001"
BSUID, NEW_BSUID = "IN.460812345678901234", "IN.999912345678905555"


def parse(msg):
	value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550751406", "phone_number_id": CREDS["phone_number_id"]}, "messages": [msg]}
	body = {"object": "whatsapp_business_account", "entry": [{"id": "W1", "changes": [{"field": "messages", "value": value}]}]}
	return WhatsAppGatewayAdapter(CREDS).parse_payload(GatewayInboundRequest(body=json.dumps(body).encode(), headers={}, method="POST"))


def text(**ids):
	return {"id": "wamid.T1", "timestamp": "1700000000", "type": "text", "text": {"body": "hi"}, **ids}


def system(kind, **fields):
	return {"id": "wamid.S1", "timestamp": "1700000000", "type": "system", "system": {"type": kind, "body": "changed", **fields.pop("system", {})}, **fields}


class TestSenderKey(unittest.TestCase):
	def test_phone_only(self):
		ev = parse(text(**{"from": PHONE})).messages[0]
		self.assertEqual(ev.sender_id, PHONE)
		self.assertNotIn("bsuid", ev.raw_payload)

	def test_bsuid_only(self):
		self.assertEqual(parse(text(user_id=BSUID)).messages[0].sender_id, BSUID)

	def test_both_phone_primary(self):
		ev = parse(text(**{"from": PHONE, "user_id": BSUID})).messages[0]
		self.assertEqual((ev.sender_id, ev.raw_payload["bsuid"]), (PHONE, BSUID))

	def test_neither_rejected(self):
		self.assertEqual(parse(text()).messages, ())


class TestIdentityChange(unittest.TestCase):
	def test_user_changed_user_id(self):
		ev = parse(system("user_changed_user_id", **{"from": PHONE, "from_user_id": BSUID, "system": {"type": "user_changed_user_id", "user_id": NEW_BSUID}})).messages[0]
		self.assertEqual(ev.kind, "system")
		self.assertEqual(ev.sender_id, PHONE)
		self.assertEqual(ev.raw_payload["bsuid"], NEW_BSUID)
		self.assertEqual(ev.raw_payload["identity_change"], {"kind": "user_changed_user_id", "old": BSUID, "new": NEW_BSUID})

	def test_user_changed_user_id_bsuid_only(self):
		ev = parse(system("user_changed_user_id", from_user_id=BSUID, system={"type": "user_changed_user_id", "user_id": NEW_BSUID})).messages[0]
		self.assertEqual(ev.sender_id, NEW_BSUID)

	def test_user_changed_number(self):
		ev = parse(system("user_changed_number", **{"from": OLD_PHONE, "from_user_id": BSUID, "system": {"type": "user_changed_number", "wa_id": PHONE}})).messages[0]
		self.assertEqual(ev.sender_id, PHONE)
		self.assertEqual(ev.raw_payload["bsuid"], BSUID)
		self.assertEqual(ev.raw_payload["identity_change"], {"kind": "user_changed_number", "old": OLD_PHONE, "new": PHONE})

	def test_identity_change_without_any_key_rejected(self):
		self.assertEqual(parse(system("user_changed_number")).messages, ())

	def test_emit_is_masked(self):
		change = {"kind": "user_changed_number", "old": OLD_PHONE, "new": PHONE}
		with patch.object(si.frappe, "publish_realtime") as rt, patch.object(si.frappe, "logger") as lg:
			si.emit_change("GW", change)
		blob = json.dumps(rt.call_args_list[0][1] | {"args": rt.call_args_list[0][0]}, default=str) + str(lg.return_value.info.call_args_list)
		for secret in (PHONE, OLD_PHONE):
			self.assertNotIn(secret, blob)
		self.assertIn(PHONE[-4:], blob)

	def test_linked_ids_follow_the_change(self):
		rows = [{"sender_id": PHONE, "raw_payload": json.dumps({"bsuid": BSUID, "identity_change": {"kind": "user_changed_number", "old": OLD_PHONE, "new": PHONE}})}]
		with patch.object(gs.frappe, "get_all", return_value=rows):
			ids = gs._whatsapp_linked_sender_ids("GW", PHONE, "WhatsApp")
		self.assertEqual(set(ids), {PHONE, BSUID})

	def test_old_number_holder_inherits_nothing(self):
		raw = json.dumps({"bsuid": BSUID, "identity_change": {"kind": "user_changed_number", "old": OLD_PHONE, "new": PHONE}})
		rows = [{"sender_id": PHONE, "raw_payload": raw}]
		with patch.object(gs.frappe, "get_all", return_value=rows):
			self.assertEqual(gs._whatsapp_linked_sender_ids("GW", OLD_PHONE, "WhatsApp"), [OLD_PHONE])

	def test_new_identity_does_not_link_retired_number(self):
		raw = json.dumps({"bsuid": BSUID, "identity_change": {"kind": "user_changed_number", "old": OLD_PHONE, "new": PHONE}})
		rows = [{"sender_id": PHONE, "raw_payload": raw}]
		with patch.object(gs.frappe, "get_all", return_value=rows):
			self.assertNotIn(OLD_PHONE, gs._whatsapp_linked_sender_ids("GW", PHONE, "WhatsApp"))
			self.assertNotIn(OLD_PHONE, gs._whatsapp_linked_sender_ids("GW", BSUID, "WhatsApp"))
