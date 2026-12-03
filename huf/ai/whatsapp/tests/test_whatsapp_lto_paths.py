# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""LTO follow-up: the expiry resolver shared by the broadcast config and the agent tool, and the agent tool path.

Pure tests (no site data): the bridge is replaced, so no Graph call is possible.
"""

from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from huf.ai.gateway_adapters.whatsapp_template_parts import limited_offer as lto
from huf.ai.tools import whatsapp

NOW_MS = 1_800_000_000_000
MIN_MS = 60_000


def _iso(ms: int, tz=timezone.utc) -> str:
	return datetime.fromtimestamp(ms / 1000, tz).isoformat()


def _codes(errors):
	return {e["code"] for e in errors}


class ResolveExpiryTest(unittest.TestCase):
	def test_nothing_given(self):
		for given in (None, "", {}, [], "  "):
			self.assertEqual(lto.resolve_expiry(given, NOW_MS), (None, []))

	def test_relative_minutes_forms(self):
		for given in (120, 120.0, "120", {"expires_in_minutes": 120}, json.dumps({"expires_in_minutes": "120"})):
			with self.subTest(given=given):
				out, errors = lto.resolve_expiry(given, NOW_MS)
				self.assertEqual(errors, [])
				self.assertEqual(out, {"expiration_time_ms": NOW_MS + 120 * MIN_MS})

	def test_relative_is_computed_from_the_clock_passed(self):
		a, _ = lto.resolve_expiry({"expires_in_minutes": 60}, NOW_MS)
		b, _ = lto.resolve_expiry({"expires_in_minutes": 60}, NOW_MS + 5 * MIN_MS)
		self.assertEqual(b["expiration_time_ms"] - a["expiration_time_ms"], 5 * MIN_MS)

	def test_absolute_iso_with_offset_and_z(self):
		target = NOW_MS + 3 * 3600_000
		for given in (_iso(target), _iso(target, timezone(timedelta(hours=5, minutes=30))), {"expires_at": _iso(target)},
		              _iso(target).replace("+00:00", "Z")):
			with self.subTest(given=given):
				out, errors = lto.resolve_expiry(given, NOW_MS)
				self.assertEqual(errors, [])
				self.assertEqual(out, {"expiration_time_ms": target})

	def test_absolute_ms_dict_passes_through(self):
		out, errors = lto.resolve_expiry({"expiration_time_ms": NOW_MS + MIN_MS}, NOW_MS)
		self.assertEqual((out, errors), ({"expiration_time_ms": NOW_MS + MIN_MS}, []))

	def test_validation_codes_and_field_name(self):
		cases = {
			"lto_expiry_past": [_iso(NOW_MS - MIN_MS), {"expires_at": _iso(NOW_MS)}],
			"lto_expiry_too_far": [_iso(NOW_MS + lto.LTO_MAX_AHEAD_MS + MIN_MS), {"expires_in_minutes": 366 * 24 * 60 + 1}],
			"lto_expiry_invalid": [0, -5, "-5", True, "not a date", {"expires_in_minutes": "soon"}, {"expires_at": "2026-13-99"}, ["x"]],
			"lto_expiry_ambiguous": [{"expires_at": _iso(NOW_MS + MIN_MS), "expires_in_minutes": 5}],
			"lto_invalid": [{"nonsense": 1}, "{not json"],
		}
		for code, values in cases.items():
			for value in values:
				with self.subTest(code=code, value=value):
					out, errors = lto.resolve_expiry(value, NOW_MS)
					self.assertIsNone(out)
					self.assertIn(code, _codes(errors))
					for e in errors:  # the argument is limited_time_offer, never limited_time_offer_params
						self.assertTrue(e["field"].startswith("limited_time_offer"), e)
						self.assertNotIn("_params", e["field"])

	def test_cap_boundary_is_inclusive(self):
		out, errors = lto.resolve_expiry({"expires_in_minutes": 366 * 24 * 60}, NOW_MS)
		self.assertEqual(errors, [])
		self.assertEqual(out["expiration_time_ms"], NOW_MS + lto.LTO_MAX_AHEAD_MS)

	def test_naive_datetime_uses_site_timezone(self):
		with patch.object(lto, "_site_tz", return_value=timezone(timedelta(hours=2))):
			out, errors = lto.resolve_expiry("2027-03-01 10:00:00", NOW_MS)
		self.assertEqual(errors, [])
		self.assertEqual(out["expiration_time_ms"], int(datetime(2027, 3, 1, 8, 0, tzinfo=timezone.utc).timestamp() * 1000))


class BridgeErrorFieldTest(unittest.TestCase):
	def test_send_component_errors_name_the_argument(self):
		from huf.ai.gateway_adapters import whatsapp_templates as wt

		_, errors = wt.build_send_components(
			[{"type": "BODY", "text": "Hi"}], [], None, None, None, {"expiration_time_ms": NOW_MS + MIN_MS}, now_ms=NOW_MS
		)
		self.assertEqual(_codes(errors), {"lto_not_expected"})
		self.assertEqual(errors[0]["field"], "limited_time_offer")
		errors = []
		lto.build_send_component({"has_expiration": True}, None, errors, NOW_MS)
		self.assertEqual(errors[0]["field"], "limited_time_offer.expiration_time_ms")
		errors = []
		lto.build_send_component({"has_expiration": False}, {"expiration_time_ms": 1}, errors, NOW_MS)
		self.assertEqual(errors[0]["field"], "limited_time_offer")
		self.assertNotIn("limited_time_offer_params", errors[0]["message"])


def _bound():
	return patch.multiple(
		whatsapp, _run_gateway=MagicMock(return_value="GW-1"), _authorize=MagicMock(return_value=None),
		_scope_refusal=MagicMock(return_value=None),
		_allowlist_refusal=MagicMock(return_value=None),  # a bench may carry a real site allow-list; no send happens here
	)


class AgentToolLtoTest(unittest.TestCase):
	def _send(self, **overrides):
		kw = {"to": "15551234567", "template_name": "huf_lto_t1", "language_code": "en"}
		kw.update(overrides)
		with _bound(), patch.object(whatsapp, "_resolve_bridge_account", return_value={"name": "ACC"}), patch.object(
			whatsapp.bridge, "send_template", return_value={"message_id": "w1", "name": "m"}
		) as send:
			result = json.loads(whatsapp.handle_action("send_template", **kw))
		return result, send

	def test_minutes_from_now_reaches_the_bridge_as_ms(self):
		import time

		before = int(time.time() * 1000)
		result, send = self._send(limited_time_offer=120)
		after = int(time.time() * 1000)
		self.assertTrue(result["success"], result)
		ms = send.call_args.kwargs["limited_time_offer"]["expiration_time_ms"]
		self.assertTrue(before + 120 * MIN_MS <= ms <= after + 120 * MIN_MS)

	def test_iso_datetime_reaches_the_bridge(self):
		import time

		target = int(time.time() * 1000) + 3 * 3600_000
		result, send = self._send(limited_time_offer=_iso(target))
		self.assertTrue(result["success"], result)
		self.assertEqual(send.call_args.kwargs["limited_time_offer"], {"expiration_time_ms": target})

	def test_omitting_it_changes_nothing(self):
		result, send = self._send()
		self.assertTrue(result["success"])
		self.assertNotIn("limited_time_offer", send.call_args.kwargs)

	def test_invalid_values_are_refused_before_any_send(self):
		for bad, code in ((-5, "lto_expiry_invalid"), ("yesterday", "lto_expiry_invalid"), ("2001-01-01T00:00:00Z", "lto_expiry_past"),
		                  (10**7, "lto_expiry_too_far")):
			with self.subTest(bad=bad):
				result, send = self._send(limited_time_offer=bad)
				self.assertFalse(result["success"])
				self.assertEqual(result["error"], "validation_failed")
				self.assertEqual(result["errors"][0]["code"], code)
				self.assertEqual(result["errors"][0]["field"].split(".")[0], "limited_time_offer")
				send.assert_not_called()

	def test_bridge_error_field_is_consistent(self):
		payload = {"success": False, "error": "validation_failed", "errors": [
			{"field": "limited_time_offer", "code": "lto_not_expected", "message": "This template has no limited-time offer."}]}
		with _bound(), patch.object(whatsapp, "_resolve_bridge_account", return_value={"name": "ACC"}), patch.object(
			whatsapp.bridge, "send_template", side_effect=whatsapp.bridge.BridgeError(payload)
		):
			result = json.loads(whatsapp.handle_action("send_template", to="15551234567", template_name="plain", limited_time_offer=30))
		self.assertEqual(result["errors"][0]["field"], "limited_time_offer")

	def test_no_bridge_account_refuses_rather_than_dropping_it(self):
		with _bound(), patch.object(whatsapp, "_resolve_bridge_account", return_value=None), patch.object(
			whatsapp, "_get_whatsapp_credentials", return_value=("PN1", "tok")
		), patch("requests.post") as post:
			result = json.loads(whatsapp.handle_action("send_template", to="15551234567", template_name="huf_lto_t1", limited_time_offer=60))
		self.assertFalse(result["success"])
		post.assert_not_called()

	def test_registry_declares_the_argument(self):
		from huf.ai.tools import _registry

		self.assertIn("limited_time_offer", json.dumps(_registry.__dict__.get("WHATSAPP_PARAMS", None) or open(_registry.__file__).read()))


if __name__ == "__main__":
	unittest.main()
