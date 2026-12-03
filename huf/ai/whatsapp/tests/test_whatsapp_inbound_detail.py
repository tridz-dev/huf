# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Inbound location / contacts: the business keeps exactly what the user sent.

System of record: ``WhatsApp Inbound Detail`` (full payload, encrypted at rest, read through
``get_inbound_detail`` with a permission check and a payload-free audit Comment). Business-facing text
(Gateway Event message_text, WhatsApp Message, flow trigger fields) carries the real values. Only technical
diagnostics (the Gateway Event raw_payload debug copy, logs) are rounded / masked, and only after the
detail row exists. Retention is a business setting: empty keeps forever.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime

from huf.ai import gateway_webhook
from huf.ai.gateway_adapters import GatewayInboundRequest, whatsapp_bridge as bridge
from huf.ai.gateway_adapters import whatsapp_inbound as inbound
from huf.ai.gateway_adapters.trigger_extras import whatsapp_fields as wf

APP_SECRET = "inbound-detail-secret"
PHONE_ID = "5550002222"
SENDER = "15551230000"
EXEC_USER = "wa-detail-exec@example.com"
DT = "WhatsApp Inbound Detail"

PIN_ONLY = {"latitude": 12.9716, "longitude": 77.5946}
PIN_PLACE = {**PIN_ONLY, "name": "Head office", "address": "MG Road, Bengaluru", "url": "https://maps.example/p/1"}
CARD = {
	"name": {"formatted_name": "Ravi Kumar", "first_name": "Ravi"},
	"phones": [{"phone": "+91 98765 43210", "type": "CELL", "wa_id": "919876543210"}],
	"org": {"company": "Acme Ltd"},
	"emails": [{"email": "ravi@acme.example", "type": "WORK"}],
}


class TestLocationRender(unittest.TestCase):
	def text(self, loc):
		return inbound.render_message_text({"type": "location", "location": loc})

	def test_pin_only_is_exact(self):
		self.assertEqual(self.text(PIN_ONLY), "[Location: 12.9716,77.5946]")

	def test_pin_with_name_address_url_is_exact(self):
		self.assertEqual(
			self.text(PIN_PLACE),
			"[Location: Head office, MG Road, Bengaluru (12.9716,77.5946) https://maps.example/p/1]",
		)

	def test_numeric_string_pin(self):
		self.assertEqual(self.text({"latitude": "12.9716", "longitude": "77.5946"}), "[Location: 12.9716,77.5946]")

	def test_partial_and_missing(self):
		self.assertEqual(self.text({"latitude": 12.9716}), "[Location: 12.9716]")
		self.assertEqual(self.text({"name": "Cafe"}), "[Location: Cafe]")
		self.assertEqual(self.text({}), "[Location]")
		self.assertEqual(self.text(None), "[Location]")
		self.assertEqual(self.text("garbage"), "[Location]")

	def test_negative_zero_never_rendered(self):
		self.assertEqual(self.text({"latitude": -0.0, "longitude": 77.5}), "[Location: 0,77.5]")

	def test_out_of_range_pin_is_invalid_data_and_dropped(self):
		self.assertEqual(self.text({"latitude": 91, "longitude": 181}), "[Location]")
		self.assertIsNone(inbound.coordinate(91, 90))
		self.assertIsNone(inbound.coordinate(float("nan"), 90))
		self.assertIsNone(inbound.coordinate(True, 90))
		self.assertEqual(inbound.coordinate(-90, 90), -90.0)
		self.assertEqual(repr(inbound.coordinate(-0.0, 90)), "0.0")


class TestContactsRender(unittest.TestCase):
	def test_single_contact_shows_real_number(self):
		self.assertEqual(
			inbound.render_message_text({"type": "contacts", "contacts": [CARD]}),
			"[Contact: Ravi Kumar +91 98765 43210]",
		)

	def test_multiple_contacts(self):
		other = {"name": {"formatted_name": "Asha"}, "phones": [{"phone": "+1 555 000 1111"}]}
		text = inbound.render_message_text({"type": "contacts", "contacts": [CARD, other]})
		self.assertEqual(text, "[Contact: Ravi Kumar +91 98765 43210]\n[Contact: Asha +1 555 000 1111]")

	def test_contact_without_phone(self):
		text = inbound.render_message_text({"type": "contacts", "contacts": [{"name": {"formatted_name": "Asha"}}]})
		self.assertEqual(text, "[Contact: Asha]")


class TestDiagnosticCopy(unittest.TestCase):
	def test_scrub_rounds_pin_and_masks_phones_only_in_the_debug_copy(self):
		msg = {"type": "location", "from": "919876543210", "location": PIN_PLACE}
		out = inbound.scrub_pii(msg)
		self.assertEqual(out["location"], {"latitude": 12.97, "longitude": 77.59})
		self.assertEqual(out["from"], "***3210")
		self.assertEqual(msg["location"], PIN_PLACE)  # the input is never mutated
		cards = inbound.scrub_pii({"type": "contacts", "contacts": [CARD]})["contacts"]
		self.assertEqual(cards[0]["phones"], [{"phone": "***3210"}])
		self.assertNotIn("98765", json.dumps(cards))

	def test_scrub_never_emits_negative_zero(self):
		out = inbound.scrub_pii({"type": "location", "location": {"latitude": -0.001, "longitude": 10.0}})
		self.assertEqual(repr(out["location"]["latitude"]), "0.0")


class TestStructuredDetail(unittest.TestCase):
	def test_location_detail_is_full(self):
		kind, payload = inbound.structured_detail({"type": "location", "location": PIN_PLACE})
		self.assertEqual(kind, "location")
		self.assertEqual(
			payload,
			{"latitude": 12.9716, "longitude": 77.5946, "name": "Head office", "address": "MG Road, Bengaluru", "url": "https://maps.example/p/1"},
		)

	def test_invalid_coordinates_left_out_of_the_record_only(self):
		_, payload = inbound.structured_detail({"type": "location", "location": {"latitude": 99, "longitude": 77.5, "name": "X"}})
		self.assertEqual(payload, {"longitude": 77.5, "name": "X"})

	def test_contacts_detail_keeps_names_phones_orgs_emails(self):
		kind, payload = inbound.structured_detail({"type": "contacts", "contacts": [CARD]})
		self.assertEqual((kind, payload), ("contacts", {"contacts": [CARD]}))

	def test_other_types_have_no_detail(self):
		self.assertIsNone(inbound.structured_detail({"type": "text", "text": {"body": "hi"}}))
		self.assertIsNone(inbound.structured_detail({"type": "location", "location": None}))
		self.assertIsNone(inbound.structured_detail("garbage"))


class TestTriggerExtrasExact(unittest.TestCase):
	def test_location_of_returns_exact_values(self):
		self.assertEqual(
			wf.location_of({"location": PIN_PLACE}),
			{"lat": 12.9716, "lng": 77.5946, "name": "Head office", "address": "MG Road, Bengaluru"},
		)

	def test_location_of_drops_invalid_and_negative_zero(self):
		out = wf.location_of({"location": {"latitude": 200, "longitude": -0.0}})
		self.assertIsNone(out["lat"])
		self.assertEqual(repr(out["lng"]), "0.0")


def _signed_request(payload):
	raw = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
	sig = "sha256=" + hmac.new(APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
	return GatewayInboundRequest(raw, headers={"X-Hub-Signature-256": sig}, query={}, method="POST")


def _payload(messages):
	value = {"messaging_product": "whatsapp", "metadata": {"phone_number_id": PHONE_ID}, "messages": messages}
	value["contacts"] = [{"wa_id": SENDER, "profile": {"name": "Ann"}}]
	return {"entry": [{"id": "biz", "changes": [{"field": "messages", "value": value}]}]}


def _location_msg(wamid, loc=None):
	return {"from": SENDER, "id": wamid, "type": "location", "location": dict(loc or PIN_PLACE)}


def _contacts_msg(wamid, cards=None):
	return {"from": SENDER, "id": wamid, "type": "contacts", "contacts": cards or [CARD]}


class TestInboundDetailOnSite(IntegrationTestCase):
	"""Real doctypes: the webhook, the Gateway Event, the WhatsApp Message mirror and the detail record."""

	def setUp(self):
		if not bridge.is_available():
			self.skipTest("frappe_whatsapp is not installed on this site")
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		for role in ("Huf Gateway User", "Huf Admin"):
			if not frappe.db.exists("Role", role):
				frappe.get_doc({"doctype": "Role", "role_name": role}).insert(ignore_permissions=True)
		user = frappe.get_doc("User", EXEC_USER) if frappe.db.exists("User", EXEC_USER) else frappe.get_doc(
			{"doctype": "User", "email": EXEC_USER, "first_name": "WA Exec", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		user.add_roles("Huf Gateway User")
		self.account = frappe.get_doc(
			{"doctype": "WhatsApp Account", "account_name": f"ID Account {suffix}", "status": "Active", "url": "https://graph.facebook.com",
			 "version": "v21.0", "phone_id": PHONE_ID, "business_id": "biz-2", "app_id": "app-2", "token": "meta-access-token",
			 "webhook_verify_token": f"verify-{suffix}", "is_default_outgoing": 1}
		).insert(ignore_permissions=True)
		integration = frappe.get_doc(
			{"doctype": "Integration Settings", "service": "whatsapp", "credentials": [
				{"key": "phone_number_id", "value": PHONE_ID}, {"key": "access_token", "value": "meta-access-token"},
				{"key": "webhook_verify_token", "value": "verify-me"}, {"key": "app_secret", "value": APP_SECRET}]}
		).insert(ignore_permissions=True)
		self.gateway = frappe.get_doc(
			{"doctype": "Gateway", "gateway_name": f"ID WhatsApp {suffix}", "provider": "WhatsApp", "is_enabled": 1,
			 "integration_settings": integration.name, "whatsapp_account": self.account.name,
			 "execution_user": EXEC_USER, "direct_policy": "Allow list"}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{"doctype": "Gateway Access Entry", "gateway": self.gateway.name, "entry_type": "Sender", "provider": "WhatsApp",
			 "external_id": SENDER, "state": "Approved"}
		).insert(ignore_permissions=True)
		for target, new in (
			("frappe.utils.get_url", lambda *a, **k: "http://gw-detail.localhost"),
			("huf.ai.gateway_webhook._ingest_rate_gate", lambda: None),
			("frappe.enqueue", lambda *a, **k: None),
		):
			patcher = patch(target, new)
			patcher.start()
			self.addCleanup(patcher.stop)
		self._prev_request = getattr(frappe.local, "request", None)
		frappe.local.request = SimpleNamespace(args={"gateway_name": self.gateway.name})
		if not getattr(frappe.local, "response", None):
			frappe.local.response = frappe._dict()
		self._prev_ip = getattr(frappe.local, "request_ip", None)
		frappe.local.request_ip = "127.0.0.1"
		self.addCleanup(self._restore)
		commit = patch.object(frappe.db, "commit")
		commit.start()
		self.addCleanup(commit.stop)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _restore(self):
		frappe.local.request = self._prev_request
		frappe.local.request_ip = self._prev_ip

	# helpers
	def post(self, messages):
		with patch("huf.ai.gateway_webhook._inbound_request", return_value=_signed_request(_payload(messages))):
			return gateway_webhook.handle_gateway_webhook()

	def event(self, wamid):
		name = frappe.db.get_value("Gateway Event", {"gateway": self.gateway.name, "provider_event_id": wamid}, "name")
		return frappe.get_doc("Gateway Event", name)

	def rows(self, wamid):
		return frappe.get_all(DT, filters={"provider_event_id": wamid}, pluck="name")

	def reader(self, roles):
		email = f"detail-{frappe.generate_hash(length=6)}@example.com"
		user = frappe.get_doc({"doctype": "User", "email": email, "first_name": "R", "send_welcome_email": 0}).insert(ignore_permissions=True)
		user.add_roles(*roles)
		return email

	# tests
	def test_location_business_views_are_exact_and_diagnostics_masked(self):
		result = self.post([_location_msg("wamid.LOC1")])
		self.assertTrue(result["success"], result)
		event = self.event("wamid.LOC1")
		expected = "[Location: Head office, MG Road, Bengaluru (12.9716,77.5946) https://maps.example/p/1]"
		self.assertEqual(event.message_text, expected)  # what agents and flows receive
		mirrored = frappe.db.get_value("WhatsApp Message", {"message_id": "wamid.LOC1"}, "message")
		self.assertEqual(mirrored, expected)  # the business-facing message record
		raw = json.loads(event.raw_payload) if isinstance(event.raw_payload, str) else event.raw_payload
		self.assertEqual(raw["message"]["location"], {"latitude": 12.97, "longitude": 77.59})  # diagnostic copy
		self.assertNotIn("12.9716", json.dumps(raw))
		self.assertNotIn("Head office", json.dumps(raw))

	def test_detail_row_once_per_wamid_and_replay_safe(self):
		self.post([_location_msg("wamid.LOC2")])
		self.post([_location_msg("wamid.LOC2")])
		rows = self.rows("wamid.LOC2")
		self.assertEqual(len(rows), 1)
		from huf.ai.whatsapp import inbound_detail

		detail = inbound_detail.get_inbound_detail(rows[0])
		self.assertEqual(detail["kind"], "location")
		self.assertEqual(detail["payload"], {"latitude": 12.9716, "longitude": 77.5946, "name": "Head office", "address": "MG Road, Bengaluru", "url": "https://maps.example/p/1"})
		self.assertEqual(detail["gateway_event"], self.event("wamid.LOC2").name)

	def test_contacts_detail_and_business_text(self):
		self.post([_contacts_msg("wamid.CON1")])
		event = self.event("wamid.CON1")
		self.assertEqual(event.message_text, "[Contact: Ravi Kumar +91 98765 43210]")
		self.assertEqual(frappe.db.get_value("WhatsApp Message", {"message_id": "wamid.CON1"}, "message"), "[Contact: Ravi Kumar +91 98765 43210]")
		from huf.ai.whatsapp import inbound_detail

		detail = inbound_detail.get_inbound_detail(self.rows("wamid.CON1")[0])
		self.assertEqual(detail["payload"], {"contacts": [CARD]})
		raw = json.dumps(event.raw_payload)
		self.assertNotIn("98765", raw)
		self.assertNotIn("ravi@acme", raw)

	def test_payload_is_encrypted_at_rest(self):
		self.post([_location_msg("wamid.ENC1")])
		name = self.rows("wamid.ENC1")[0]
		column = frappe.db.get_value(DT, name, "payload")
		self.assertNotIn("12.9716", str(column))
		stored = frappe.db.sql("select `password` from `__Auth` where doctype=%s and name=%s and fieldname='payload'", (DT, name))
		self.assertTrue(stored)
		self.assertNotIn("12.9716", stored[0][0])
		self.assertNotIn("Head office", stored[0][0])

	def test_scrub_only_after_the_detail_insert(self):
		with patch("huf.ai.whatsapp.inbound_detail.store_detail", side_effect=RuntimeError("db down")):
			result = self.post([_location_msg("wamid.FAIL1")])
		self.assertTrue(result["success"], result)  # never a 5xx
		event = self.event("wamid.FAIL1")
		raw = event.raw_payload if isinstance(event.raw_payload, dict) else json.loads(event.raw_payload)
		self.assertEqual(raw["message"]["location"], PIN_PLACE)  # original payload intact: nothing is lost
		self.assertIn("inbound_detail_error", raw)
		self.assertNotIn("12.9716", raw["inbound_detail_error"])
		self.assertEqual(self.rows("wamid.FAIL1"), [])
		self.assertTrue(event.message_text.startswith("[Location: Head office"))

	def test_error_log_text_has_no_values(self):
		with patch("huf.ai.whatsapp.inbound_detail.store_detail", side_effect=RuntimeError("boom 12.9716 Head office")), patch("frappe.log_error") as log:
			self.post([_location_msg("wamid.FAIL2")])
		logged = " ".join(str(a) for call in log.call_args_list for a in (*call.args, *call.kwargs.values()))
		self.assertNotIn("12.9716", logged)
		self.assertNotIn("Head office", logged)

	def test_flow_trigger_fields_are_exact(self):
		self.post([_location_msg("wamid.TRG1")])
		from huf.ai.gateway_adapters import whatsapp_hooks  # noqa: F401  registers the hooks
		from huf.ai.gateway_adapters import provider_hooks

		extras = provider_hooks.get("WhatsApp", "extra_event_fields")(self.event("wamid.TRG1"), self.gateway, SENDER)
		self.assertEqual(extras["location"], {"lat": 12.9716, "lng": 77.5946, "name": "Head office", "address": "MG Road, Bengaluru"})

	def test_permission_and_audit_of_get_inbound_detail(self):
		from huf.ai.whatsapp import inbound_detail

		self.post([_location_msg("wamid.PERM1")])
		name = self.rows("wamid.PERM1")[0]
		outsider = self.reader(["Huf Gateway User"])
		frappe.set_user(outsider)
		with self.assertRaises(frappe.PermissionError):
			inbound_detail.get_inbound_detail(name)
		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.count("Comment", {"reference_doctype": DT, "reference_name": name}), 0)  # denied reads are not payload reads
		allowed = self.reader(["Huf Admin"])
		frappe.set_user(allowed)
		detail = inbound_detail.get_inbound_detail(name)
		self.assertEqual(detail["payload"]["latitude"], 12.9716)
		frappe.set_user("Administrator")
		comments = frappe.get_all("Comment", filters={"reference_doctype": DT, "reference_name": name}, fields=["content", "owner"])
		self.assertEqual(len(comments), 1)
		self.assertEqual(comments[0].owner, allowed)
		self.assertNotIn("12.9716", comments[0].content)
		self.assertNotIn("Head office", comments[0].content)

	def test_retention_empty_keeps_and_set_erases_after(self):
		from huf.ai.whatsapp import inbound_detail

		self.post([_location_msg("wamid.RET1")])
		name = self.rows("wamid.RET1")[0]
		self.assertIsNone(frappe.db.get_value(DT, name, "expires_on"))  # default: keep
		frappe.db.set_value(DT, name, "creation", now_datetime() - timedelta(days=4000))
		self.assertEqual(inbound_detail.purge_expired(), 0)
		self.assertTrue(frappe.db.exists(DT, name))  # empty retention: kept forever, however old
		frappe.db.set_value("Gateway", self.gateway.name, "inbound_detail_retention_days", 30)
		self.post([_contacts_msg("wamid.RET2")])
		young = self.rows("wamid.RET2")[0]
		self.assertIsNotNone(frappe.db.get_value(DT, young, "expires_on"))
		self.assertEqual(inbound_detail.purge_expired(), 0)  # the old row predates the setting: it carries no expiry
		frappe.db.set_value(DT, young, "expires_on", add_days(now_datetime(), -1))
		self.assertEqual(inbound_detail.purge_expired(), 1)
		self.assertFalse(frappe.db.exists(DT, young))
		self.assertFalse(frappe.db.sql("select 1 from `__Auth` where doctype=%s and name=%s", (DT, young)))
		self.assertTrue(frappe.db.exists(DT, name))

	def _other_gateway(self):
		suffix = frappe.generate_hash(length=6)
		return frappe.get_doc(
			{"doctype": "Gateway", "gateway_name": f"ID Other {suffix}", "provider": "WhatsApp", "is_enabled": 0,
			 "execution_user": EXEC_USER, "direct_policy": "Allow list"}
		).insert(ignore_permissions=True)

	def test_store_detail_is_scoped_by_gateway(self):
		from huf.ai.whatsapp import inbound_detail

		first = inbound_detail.store_detail(self.gateway.name, "wamid.GW1", "location", PIN_PLACE)
		other = self._other_gateway()
		with self.assertRaises(inbound_detail.GatewayMismatch):
			inbound_detail.store_detail(other.name, "wamid.GW1", "location", {"latitude": 1, "longitude": 2})
		self.assertEqual(frappe.db.get_value(DT, first, "gateway"), self.gateway.name)  # never re-pointed
		self.assertEqual(inbound_detail.get_for_event(self.gateway.name, "wamid.GW1")["payload"], PIN_PLACE)
		self.assertEqual(inbound_detail.store_detail(self.gateway.name, "wamid.GW1", "location", PIN_PLACE), first)  # replay

	def test_gateway_mismatch_keeps_original_payload_in_raw(self):
		from huf.ai.whatsapp import inbound_detail

		inbound_detail.store_detail(self._other_gateway().name, "wamid.GW2", "location", PIN_ONLY)
		result = self.post([_location_msg("wamid.GW2")])
		self.assertTrue(result["success"], result)
		raw = self.event("wamid.GW2").raw_payload
		raw = raw if isinstance(raw, dict) else json.loads(raw)
		self.assertEqual(raw["message"]["location"], PIN_PLACE)
		self.assertIn("inbound_detail_error", raw)

	def test_concurrent_duplicate_insert_rereads_the_row(self):
		from huf.ai.whatsapp import inbound_detail

		winner = inbound_detail.store_detail(self.gateway.name, "wamid.RACE1", "location", PIN_PLACE)
		real = frappe.db.get_value
		calls = {"n": 0}

		def blind_first_lookup(doctype, filters=None, *args, **kwargs):
			if doctype == DT and calls["n"] == 0:
				calls["n"] += 1
				return None  # the other request's row is not visible yet
			return real(doctype, filters, *args, **kwargs)

		with patch.object(frappe.db, "get_value", side_effect=blind_first_lookup):
			name = inbound_detail.store_detail(self.gateway.name, "wamid.RACE1", "location", PIN_PLACE)
		self.assertEqual(name, winner)
		self.assertEqual(len(self.rows("wamid.RACE1")), 1)

	def test_failed_insert_has_no_error_note_field(self):
		self.assertFalse(frappe.get_meta(DT).has_field("error_note"))  # the failure marker lives on raw_payload

	def test_recompute_expires_on_applies_a_changed_retention(self):
		from huf.ai.whatsapp import inbound_detail

		self.post([_location_msg("wamid.RC1")])
		name = self.rows("wamid.RC1")[0]
		created = now_datetime() - timedelta(days=10)
		frappe.db.set_value(DT, name, "created_at", created)
		self.assertIsNone(frappe.db.get_value(DT, name, "expires_on"))
		frappe.db.set_value("Gateway", self.gateway.name, "inbound_detail_retention_days", 30)
		self.assertIsNone(frappe.db.get_value(DT, name, "expires_on"))  # fixed at insert: no silent change
		self.assertEqual(inbound_detail.recompute_expires_on(self.gateway.name), 1)
		self.assertEqual(frappe.db.get_value(DT, name, "expires_on").date(), add_days(created, 30).date())
		frappe.db.set_value("Gateway", self.gateway.name, "inbound_detail_retention_days", 0)
		inbound_detail.recompute_expires_on(self.gateway.name)
		self.assertIsNone(frappe.db.get_value(DT, name, "expires_on"))  # empty retention: kept

	def test_recompute_is_admin_only(self):
		from huf.ai.whatsapp import inbound_detail

		frappe.set_user(self.reader(["Huf Gateway User"]))
		with self.assertRaises(frappe.PermissionError):
			inbound_detail.recompute_expires_on_action(self.gateway.name)
		frappe.set_user("Administrator")
		self.assertEqual(inbound_detail.recompute_expires_on_action(self.gateway.name), 0)

	def test_malformed_location_is_never_a_5xx(self):
		for index, loc in enumerate(({"latitude": "abc", "longitude": None}, {}, {"latitude": [1], "longitude": {"a": 1}}, "str", 12)):
			result = self.post([{"from": SENDER, "id": f"wamid.BAD{index}", "type": "location", "location": loc}])
			self.assertTrue(result["success"], result)
		result = self.post([{"from": SENDER, "id": "wamid.BADC", "type": "contacts", "contacts": ["x", None, {"phones": "no"}]}])
		self.assertTrue(result["success"], result)
