"""T1: failure notice on a real Gateway, Integration Settings and Gateway Event (no LLM, no network).

The agent run is represented by a failed result dict and ``send_gateway_reply`` by a recorder, so this checks
the DB-bound parts the mock tests cannot: Failed status and delivery_error, reply_status, the encrypted
``fallback_reply_text`` credential row being decrypted, the Gateway round-trip of the two fields, and the
at-most-once claim.
"""

import frappe
from frappe.tests import IntegrationTestCase
from unittest.mock import patch

from huf.ai import gateway_service as gs
from huf.ai.gateways import reliability

DEFAULT = "Sorry, something went wrong. Please try again."
SECRET_ERROR = "provider_auth: API key not valid sk-live-SECRET https://generativelanguage.googleapis.com/v1/x " + "x" * 300


class TestGatewayFailureNoticeDb(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._docs = []
		self._keys = []
		self.sent = []
		self.targets = []
		p = patch("huf.ai.gateway_webhook.send_gateway_reply", side_effect=self._send)
		p.start()
		self.addCleanup(p.stop)
		self._clear_keys()

	def tearDown(self):
		self._clear_keys()
		frappe.set_user("Administrator")
		for dt, name in reversed(self._docs):
			frappe.delete_doc(dt, name, force=True, ignore_permissions=True)
		frappe.db.commit()

	# -- helpers ------------------------------------------------------------------------
	def _send(self, gateway, target, text, **_kw):
		self.sent.append(text)
		self.targets.append(target)
		return frappe._dict(provider_message_id="tg-501")

	def _clear_keys(self):
		# The once-claims live in the cache and outlive a run: clear them so reruns are not flaky.
		for key in self._keys:
			frappe.cache().delete_value(key)

	def _track(self, event_name):
		for key in (f"huf_gw_fallback_reply:{event_name}:error", f"huf:gw_notice:failure:{event_name}"):
			frappe.cache().delete_value(key)
			self._keys.append(key)

	def _gateway(self, row_text=None, **overrides):
		integration = ""
		if row_text is not None:
			doc = frappe.get_doc(
				{
					"doctype": "Integration Settings",
					"service": "telegram",
					"credentials": [
						{"key": "token", "value": "tok"},
						{"key": "fallback_reply_text", "value": row_text},
						{"key": "webhook_secret", "value": "whsec-test"},
					],
				}
			).insert(ignore_permissions=True)
			self._docs.append(("Integration Settings", doc.name))
			integration = doc.name
		values = {
			"doctype": "Gateway",
			"gateway_name": frappe.generate_hash(length=10),
			"provider": "Telegram",
			"is_enabled": 0,
			"direct_policy": "Pairing",
			"integration_settings": integration,
		}
		values.update(overrides)
		gw = frappe.get_doc(values).insert(ignore_permissions=True)
		self._docs.append(("Gateway", gw.name))
		return gw

	def _event(self, gw, **kw):
		values = {
			"doctype": "Gateway Event",
			"gateway": gw.name,
			"idempotency_key": frappe.generate_hash(length=16),
			"sender_id": "555",
			"conversation_id": "555",
			"status": "Running",
		}
		values.update(kw)
		ev = frappe.get_doc(values).insert(ignore_permissions=True)
		self._docs.append(("Gateway Event", ev.name))
		self._track(ev.name)
		return ev

	def _fail(self, ev, gw, reason=SECRET_ERROR):
		return gs._fail_event_for_agent_run(ev, gw, {"success": False}, "provider_auth", reason)

	# -- tests --------------------------------------------------------------------------
	def test_gateway_roundtrips_both_fields_with_defaults(self):
		gw = self._gateway()
		fresh = frappe.get_doc("Gateway", gw.name)
		self.assertEqual(int(fresh.suppress_error_reply or 0), 0)
		self.assertFalse(fresh.error_reply_text)
		fresh.suppress_error_reply = 1
		fresh.error_reply_text = "Back soon"
		fresh.save(ignore_permissions=True)
		again = frappe.get_doc("Gateway", gw.name)
		self.assertEqual((int(again.suppress_error_reply), again.error_reply_text), (1, "Back soon"))

	def test_failure_marks_event_failed_and_sends_the_default_apology(self):
		gw = self._gateway()
		ev = self._event(gw)
		out = self._fail(ev, gw)
		self.assertTrue(out["fallback_sent"])
		self.assertEqual(self.sent, [DEFAULT])
		ev.reload()
		self.assertEqual(ev.status, "Failed")
		self.assertTrue(ev.error_message.startswith("provider_auth:"))
		self.assertLessEqual(len(ev.delivery_error), 140)
		self.assertEqual((ev.reply_message_id, ev.reply_status), ("tg-501", "sent"))
		# The user-facing text never carries the provider error.
		self.assertNotIn("sk-live", self.sent[0])

	def test_opt_out_sends_nothing_and_leaves_reply_status_empty(self):
		gw = self._gateway(suppress_error_reply=1, error_reply_text="Custom")
		ev = self._event(gw)
		out = self._fail(ev, gw)
		self.assertFalse(out["fallback_sent"])
		self.assertEqual(self.sent, [])
		ev.reload()
		self.assertEqual(ev.status, "Failed")
		self.assertFalse(ev.reply_status)
		self.assertFalse(ev.reply_message_id)

	def test_own_text_beats_the_credential_row(self):
		gw = self._gateway(row_text="From the row", error_reply_text="Own text")
		self._fail(self._event(gw), gw)
		self.assertEqual(self.sent, ["Own text"])

	def test_encrypted_credential_row_is_decrypted_and_sent(self):
		gw = self._gateway(row_text="  Row apology  ")
		row = frappe.get_doc("Integration Settings", gw.integration_settings).credentials[1]
		self.assertNotEqual(row.value, "  Row apology  ")  # stored masked, not in clear
		self._fail(self._event(gw), gw)
		self.assertEqual(self.sent, ["Row apology"])

	def test_empty_row_falls_back_to_the_default(self):
		gw = self._gateway(row_text="")
		self._fail(self._event(gw), gw)
		self.assertEqual(self.sent, [DEFAULT])

	def test_second_failure_for_the_same_event_sends_no_duplicate(self):
		gw = self._gateway()
		ev = self._event(gw)
		self.assertTrue(self._fail(ev, gw)["fallback_sent"])
		self.assertFalse(self._fail(ev, gw)["fallback_sent"])
		self.assertEqual(len(self.sent), 1)

	def test_opted_out_sender_gets_no_notice(self):
		gw = self._gateway()
		ev = self._event(gw)
		with patch.object(gs, "is_opted_out", return_value=True):
			self.assertFalse(self._fail(ev, gw)["fallback_sent"])
		self.assertEqual(self.sent, [])

	def test_hook_notice_uses_the_same_resolution_and_stays_once(self):
		gw = self._gateway(row_text="Row apology")
		ev = self._event(gw)
		self.assertTrue(reliability.on_run_failure(gw, ev, "agent", RuntimeError(SECRET_ERROR)))
		self.assertFalse(reliability.on_run_failure(gw, ev, "agent", RuntimeError(SECRET_ERROR)))
		self.assertEqual(self.sent, ["Row apology"])
		self.assertNotIn("SECRET", self.sent[0])

	def test_hook_default_text_carries_the_event_reference(self):
		gw = self._gateway()
		ev = self._event(gw)
		reliability.on_run_failure(gw, ev, "agent", RuntimeError("x"))
		self.assertEqual(self.sent, [f"{DEFAULT} ({ev.name})"])

	def test_notice_does_not_need_the_execution_user(self):
		gw = self._gateway()
		ev = self._event(gw)
		frappe.set_user("Guest")
		try:
			self.assertTrue(self._fail(ev, gw)["fallback_sent"])
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(self.sent, [DEFAULT])

	def test_notice_target_is_the_senders_conversation(self):
		gw = self._gateway()
		ev = self._event(gw, conversation_id="777")
		self._fail(ev, gw)
		self.assertEqual(self.targets[0].conversation_id, "777")
