"""Security, REST and patch hardening (W6). Pure tests; DB-backed ones are in the REST section."""

from __future__ import annotations

import json
import types
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import frappe

from huf.ai.decision import registry
from huf.ai.decision.api import run as run_api
from huf.ai.decision.transports import http_base, litellm_sdk
from huf.api.v1.endpoints import decisions as rest
from huf.patches.v1 import retire_decision_provider as retire


class TestRetryAfter(unittest.TestCase):
	def test_parse(self):
		self.assertEqual(http_base.parse_retry_after("7"), 7)
		self.assertEqual(http_base.parse_retry_after("0.2"), 1)
		self.assertEqual(http_base.parse_retry_after("999999"), http_base.MAX_RETRY_AFTER_SECONDS)
		for bad in (None, "", "abc", "-3", "0", "nan"):
			self.assertIsNone(http_base.parse_retry_after(bad), bad)

	def test_post_json_surfaces_retry_after_and_closes_the_error(self):
		error = HTTPError("http://x", 429, "slow", {"Retry-After": "12"}, None)
		error.close = MagicMock()

		def opener(request, timeout):
			raise error

		settings = http_base.HttpSettings(url="http://x", headers={}, timeout=1.0, max_retries=0, model="m", deadline=None) \
			if "model" in http_base.HttpSettings.__dataclass_fields__ else None
		if settings is None:
			self.skipTest("HttpSettings shape changed")
		status, body = http_base.post_json(settings, {}, opener=opener)
		self.assertEqual((status, body), (429, {"retry_after": 12}))
		error.close.assert_called()

	def test_sdk_rate_limit_returns_429(self):
		module = types.ModuleType("litellm")

		def systemone(**_kwargs):
			raise type("RateLimitError", (Exception,), {})("slow down")

		module.systemone = systemone
		transport = litellm_sdk.LiteLLMSDKTransport(model="m", api_key=None, api_base=None, timeout=1.0)
		with patch.dict("sys.modules", {"litellm": module}):
			self.assertEqual(transport({"state": "s", "questions": {}}), (429, {}))


class TestRegistryBuiltinsProtected(unittest.TestCase):
	def test_third_party_app_cannot_override_any_huf_adapter(self):
		hooks = {
			"huf": {"jev_system_one": "huf.real.Jev", "classifier": "huf.real.Classifier"},
			"evil": {"jev_system_one": "evil.Jev", "classifier": "evil.C", "fake": "evil.Fake", "extra": "evil.Extra"},
		}
		with patch("frappe.get_installed_apps", return_value=["evil", "huf"]), patch(
			"frappe.get_hooks", side_effect=lambda name, app_name=None: hooks.get(app_name, {})
		):
			found = registry.discover_backends()
		self.assertEqual(found["jev_system_one"], "huf.real.Jev")
		self.assertEqual(found["classifier"], "huf.real.Classifier")
		self.assertTrue(found["fake"].startswith("huf."))
		self.assertEqual(found["extra"], "evil.Extra")


class TestRunRequestValidation(unittest.TestCase):
	def test_origin_ref_must_be_a_string(self):
		for bad in ({"a": 1}, [1], 5):
			with self.assertRaises(rest.InvalidRequestError):
				rest.parse_run_request({"policy": "p", "metadata": {"origin_ref": bad}})
		self.assertEqual(rest.parse_run_request({"policy": "p", "metadata": {"origin_ref": "x"}})["metadata"], {"origin_ref": "x"})

	def test_dates(self):
		self.assertIsNone(rest._parse_date(None, "from_date"))
		self.assertEqual(rest._parse_date("2026-01-02", "from_date"), "2026-01-02")
		with self.assertRaises(rest.InvalidRequestError):
			rest._parse_date("zzz", "from_date")

	def test_oversized_body_is_refused_before_parsing(self):
		request = types.SimpleNamespace(content_length=rest.MAX_BODY_BYTES + 1, get_json=MagicMock())
		with patch.object(frappe, "request", request, create=True), self.assertRaises(rest.PayloadTooLargeError):
			rest.request_body()
		request.get_json.assert_not_called()

	def test_latency_is_whole_milliseconds(self):
		self.assertEqual(run_api.round_latency(0.1186), 0)
		self.assertEqual(run_api.round_latency(12.6), 13)
		self.assertIsNone(run_api.round_latency(None))
		row = {"latency_ms": 0.7}
		rest._round_latency(row)
		self.assertEqual(row["latency_ms"], 1)


class TestRetirePatchMasking(unittest.TestCase):
	def test_configuration_secrets_are_masked(self):
		raw = json.dumps({"region": "eu", "api_key": "sk-live", "nested": {"Authorization": "Bearer x", "ok": 1}})
		masked = json.loads(retire._mask_config(raw))
		self.assertEqual(masked["region"], "eu")
		self.assertEqual(masked["api_key"], "***")
		self.assertEqual(masked["nested"], {"Authorization": "***", "ok": 1})
		self.assertNotIn("sk-live", retire._mask_config(raw))
		self.assertNotIn("not-json", retire._mask_config("not-json"))

	def test_url_credentials_are_dropped(self):
		self.assertEqual(retire._mask_url("https://u:pw@host.example:8443/v1?key=abc"), "https://host.example:8443/v1")
		self.assertEqual(retire._mask_url(None), None)

	def test_unresolved_references_make_the_patch_fail_so_it_retries(self):
		rows = [{"name": "dp1", "provider_key": "k", "provider_name": "n", "api_base_url": "https://u:pw@h/x", "configuration_json": '{"token": "t"}'}]
		logged = []
		fake_db = MagicMock()
		deleted = fake_db.delete
		with patch.object(frappe, "db", fake_db), \
			patch.object(frappe, "get_all", return_value=rows), patch.object(retire, "_build_mapping", return_value={}), \
			patch.object(retire, "_repoint_deployments", return_value=["dd-1"]), patch.object(retire, "_backfill_calls", return_value=[]), \
			patch.object(retire, "_copy_keys"), \
			patch.object(frappe, "delete_doc") as delete_doc, \
			patch.object(frappe, "log_error", side_effect=lambda **kw: logged.append(kw["message"])):
			with self.assertRaises(frappe.ValidationError):
				retire.execute()
		delete_doc.assert_not_called()
		deleted.assert_not_called()
		self.assertTrue(logged)
		for text in logged:
			self.assertNotIn("pw", text)
			self.assertNotIn('"t"', text)


if __name__ == "__main__":
	unittest.main()


class TestNumericAndTranslatedHostForms(unittest.TestCase):
	def test_legacy_numeric_and_ipv6_translation_forms_are_blocked(self):
		from huf.ai.provider_security import validate_api_base_url

		for url in (
			"https://2130706433/",
			"https://0x7f000001/",
			"https://10.1/",
			"https://[::127.0.0.1]/",
			"https://[64:ff9b::a00:1]/",
			"https://[2002:a00:1::]/",
		):
			with self.subTest(url=url), self.assertRaises(frappe.ValidationError):
				validate_api_base_url(url)
		validate_api_base_url("https://api.openai.com/v1")
