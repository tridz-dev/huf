# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""F10: phone-number messaging tier and quality rating (read-only Graph GET + quality webhook)."""

import json
import pathlib
import unittest
from unittest.mock import MagicMock, patch

from huf.ai.gateway_adapters.types import GatewayInboundRequest
from huf.ai.gateway_adapters.whatsapp import WhatsAppGatewayAdapter
from huf.ai.whatsapp import whatsapp_phone_health as ph

FIXTURES = pathlib.Path(__file__).parent / "fixtures"
CREDS = {"phone_number_id": "106540352242922", "access_token": "t", "webhook_verify_token": "v", "app_secret": "s"}
ACCT = {"name": "A1", "phone_id": "PH1", "token": "SECRET-TOKEN", "url": "https://graph.facebook.com", "version": "v21.0"}


def resp(status=200, body=None):
	r = MagicMock()
	r.status_code = status
	r.json.return_value = body if body is not None else {}
	r.text = json.dumps(body or {})
	return r


class TestFetch(unittest.TestCase):
	def test_success_returns_tier_and_quality_via_read_only_get(self):
		get = MagicMock(return_value=resp(200, {"id": "PH1", "messaging_limit_tier": "TIER_1K", "quality_rating": "GREEN", "display_phone_number": "+1 555"}))
		out = ph.fetch_phone_health(ACCT, http_get=get)
		self.assertTrue(out["ok"])
		self.assertEqual((out["messaging_limit_tier"], out["quality_rating"]), ("TIER_1K", "GREEN"))
		url = get.call_args.args[0]
		self.assertTrue(url.startswith("https://graph.facebook.com/v21.0/PH1"))
		self.assertIn("messaging_limit_tier", get.call_args.kwargs["params"]["fields"])
		self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer SECRET-TOKEN")

	def test_4xx_is_an_error_without_secret(self):
		get = MagicMock(return_value=resp(400, {"error": {"message": "Bad token SECRET-TOKEN", "code": 190}}))
		out = ph.fetch_phone_health(ACCT, http_get=get)
		self.assertFalse(out["ok"])
		self.assertNotIn("SECRET-TOKEN", json.dumps(out))

	def test_missing_fields_is_an_error_not_a_clear(self):
		out = ph.fetch_phone_health(ACCT, http_get=MagicMock(return_value=resp(200, {"id": "PH1"})))
		self.assertFalse(out["ok"])

	def test_network_exception_is_an_error(self):
		out = ph.fetch_phone_health(ACCT, http_get=MagicMock(side_effect=RuntimeError("boom SECRET-TOKEN")))
		self.assertFalse(out["ok"])
		self.assertNotIn("SECRET-TOKEN", json.dumps(out))

	def test_partial_fields_keep_only_present_values(self):
		out = ph.fetch_phone_health(ACCT, http_get=MagicMock(return_value=resp(200, {"quality_rating": "YELLOW"})))
		self.assertTrue(out["ok"])
		self.assertNotIn("messaging_limit_tier", out)


class TestRefresh(unittest.TestCase):
	def test_success_stores_values(self):
		get = MagicMock(return_value=resp(200, {"messaging_limit_tier": "TIER_1K", "quality_rating": "GREEN"}))
		with patch.object(ph, "_account_for_gateway", return_value=ACCT), patch.object(ph.frappe.db, "set_value") as sv:
			out = ph.refresh_gateway("GW-1", http_get=get)
		self.assertTrue(out["ok"])
		vals = sv.call_args.args[2]
		self.assertEqual(vals["wa_messaging_limit_tier"], "TIER_1K")
		self.assertEqual(vals["wa_quality_rating"], "GREEN")
		self.assertEqual(vals["wa_health_error"], "")

	def test_error_keeps_old_values_and_logs(self):
		get = MagicMock(return_value=resp(500, {"error": {"message": "x"}}))
		with (
			patch.object(ph, "_account_for_gateway", return_value=ACCT),
			patch.object(ph.frappe.db, "set_value") as sv,
			patch.object(ph.frappe, "log_error") as log,
		):
			out = ph.refresh_gateway("GW-1", http_get=get)
		self.assertFalse(out["ok"])
		written = sv.call_args.args[2]
		self.assertNotIn("wa_messaging_limit_tier", written)
		self.assertNotIn("wa_quality_rating", written)
		self.assertTrue(written["wa_health_error"])
		log.assert_called_once()

	def test_no_account_makes_no_call_and_no_write(self):
		get = MagicMock()
		with patch.object(ph, "_account_for_gateway", return_value=None), patch.object(ph.frappe.db, "set_value") as sv:
			out = ph.refresh_gateway("GW-1", http_get=get)
		self.assertFalse(out["ok"])
		get.assert_not_called()
		sv.assert_not_called()


class TestWebhook(unittest.TestCase):
	def _parsed(self):
		body = (FIXTURES / "phone_number_quality_update.json").read_bytes()
		return WhatsAppGatewayAdapter(CREDS).parse_payload(GatewayInboundRequest(body=body, headers={}, method="POST"))

	def test_adapter_routes_quality_update_as_account_event(self):
		ev = self._parsed().account_events
		self.assertEqual(len(ev), 1)
		self.assertEqual(ev[0]["field"], "phone_number_quality_update")
		self.assertEqual(ev[0]["waba_id"], "WABA-100")

	def test_event_updates_tier(self):
		ev = self._parsed().account_events[0]
		from huf.ai.whatsapp import account_events as ae

		with patch.object(ae, "_gateway_identity", return_value={"phone_number_id": "p", "waba_id": "WABA-100"}), patch.object(ph.frappe.db, "set_value") as sv:
			out = ae.apply_account_event(ev, "GW-1")
		self.assertEqual(out, ["GW-1"])
		self.assertEqual(sv.call_args.args[2]["wa_messaging_limit_tier"], "TIER_10K")

	def test_other_waba_is_dropped(self):
		ev = self._parsed().account_events[0]
		from huf.ai.whatsapp import account_events as ae

		with patch.object(ae, "_gateway_identity", return_value={"phone_number_id": "p", "waba_id": "OTHER"}), patch.object(ph.frappe.db, "set_value") as sv:
			self.assertEqual(ae.apply_account_event(ev, "GW-1"), [])
		sv.assert_not_called()

	def test_event_without_values_changes_nothing(self):
		with patch.object(ph.frappe.db, "set_value") as sv:
			self.assertFalse(ph.apply_quality_update({"event": "UPGRADE"}, "GW-1"))
		sv.assert_not_called()
