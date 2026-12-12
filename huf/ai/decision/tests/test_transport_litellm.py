"""LiteLLM proxy and optional SDK transports: no hard dependency on litellm."""

import subprocess
import sys
import types
import unittest
from unittest.mock import patch

from huf.ai.decision.transports import litellm_sdk
from huf.ai.decision.transports.base import (
	TransportAuthError, TransportConfigError, TransportTimeout, TransportUnavailable,
)
from huf.ai.decision.transports.litellm_proxy import LiteLLMProxyDecisionsTransport, LiteLLMProxySystemOneTransport
from huf.ai.decision.tests._transport_helpers import (
	OPENAI_RESPONSE, SECRET, SYSTEMONE_PAYLOAD, FakeOpener, deployment, patched_provider, provider,
)


class TestProxy(unittest.TestCase):
	def test_ids_and_availability(self):
		self.assertEqual(LiteLLMProxySystemOneTransport.info.id, "litellm_proxy_systemone")
		self.assertEqual(LiteLLMProxyDecisionsTransport.info.id, "litellm_proxy_decisions")
		self.assertTrue(LiteLLMProxySystemOneTransport.info.available)
		self.assertEqual(LiteLLMProxyDecisionsTransport.info.default_endpoint_path, "/v1/decisions")

	def test_systemone_bearer_and_alias(self):
		opener = FakeOpener((200, {"answers": {}}))
		with patched_provider(provider()):
			t = LiteLLMProxySystemOneTransport.from_deployment(
				deployment(transport_config_json='{"litellm_model": "alias-x"}'), timeout=5.0, opener=opener)
		t(SYSTEMONE_PAYLOAD)
		self.assertEqual(opener.last_headers["authorization"], f"Bearer {SECRET}")
		self.assertEqual(opener.last_body["model"], "alias-x")
		self.assertEqual(opener.last_body["state"], SYSTEMONE_PAYLOAD["state"])

	def test_decisions_alias_and_translation(self):
		opener = FakeOpener((200, OPENAI_RESPONSE))
		with patched_provider(provider()):
			t = LiteLLMProxyDecisionsTransport.from_deployment(
				deployment(transport_config_json='{"litellm_model": "alias-y"}'), timeout=5.0, opener=opener)
		status, body = t(SYSTEMONE_PAYLOAD)
		self.assertEqual(opener.last_body["model"], "alias-y")
		self.assertEqual(body["answers"]["dept"]["choice"], "shipping")

	def test_import_does_not_load_litellm(self):
		code = (
			"import sys, huf.ai.decision.transports.litellm_proxy, huf.ai.decision.transports.registry as r;"
			"r.list_transports();"
			"sys.exit(1 if 'litellm' in sys.modules else 0)"
		)
		result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
		self.assertEqual(result.returncode, 0, result.stderr[-500:])


class TestSdk(unittest.TestCase):
	def test_parse_version(self):
		self.assertEqual(litellm_sdk.parse_version("1.83.0"), (1, 83, 0))
		self.assertEqual(litellm_sdk.parse_version("1.104.3.dev1"), (1, 104, 3))
		self.assertEqual(litellm_sdk.parse_version("1.105.0rc1"), (1, 105, 0))
		self.assertEqual(litellm_sdk.parse_version("x"), ())

	def probe(self, version, installed=True):
		spec = object() if installed else None
		with patch("importlib.util.find_spec", return_value=spec), patch("importlib.metadata.version", return_value=version):
			return litellm_sdk._probe()

	def test_probe_states(self):
		self.assertEqual(self.probe("1.83.0"), (False, "litellm 1.83.0 < 1.104.3"))
		self.assertEqual(self.probe("1.104.3"), (True, None))
		self.assertEqual(self.probe("1.110.0"), (True, None))
		ok, reason = self.probe("1.0", installed=False)
		self.assertFalse(ok)
		self.assertIn("not installed", reason)

	def test_probe_never_raises(self):
		with patch("importlib.util.find_spec", side_effect=RuntimeError):
			self.assertFalse(litellm_sdk._probe()[0])

	def test_info_reflects_probe(self):
		with patch.object(litellm_sdk, "_probe", return_value=(False, "nope")):
			self.assertFalse(litellm_sdk.LiteLLMSDKTransport.info.available)
			self.assertEqual(litellm_sdk.LiteLLMSDKTransport.info.unavailable_reason, "nope")

	def test_from_deployment_unavailable(self):
		with patch.object(litellm_sdk, "_probe", return_value=(False, "nope")):
			with self.assertRaises(TransportConfigError):
				litellm_sdk.LiteLLMSDKTransport.from_deployment(deployment(), timeout=5.0)

	def fake_litellm(self, **behaviour):
		module = types.ModuleType("litellm")
		def systemone(**kwargs):
			module.kwargs = kwargs
			if "raises" in behaviour:
				raise behaviour["raises"]
			return behaviour["result"]
		module.systemone = systemone
		return module

	def transport(self):
		with patch.object(litellm_sdk, "_probe", return_value=(True, None)), patched_provider(provider()):
			return litellm_sdk.LiteLLMSDKTransport.from_deployment(
				deployment(transport_config_json='{"litellm_model": "cloudflare/clef-flash"}'), timeout=5.0)

	def test_call_success_and_arguments(self):
		fake = self.fake_litellm(result={"answers": {"urgent": {"noul": 1}}})
		with patch.dict(sys.modules, {"litellm": fake}):
			status, body = self.transport()(SYSTEMONE_PAYLOAD)
		self.assertEqual((status, body["answers"]["urgent"]), (200, {"noul": 1}))
		self.assertEqual(fake.kwargs["model"], "cloudflare/clef-flash")
		self.assertEqual(fake.kwargs["api_key"], SECRET)

	def test_exceptions_mapped_by_class_name(self):
		cases = {
			"AuthenticationError": TransportAuthError, "Timeout": TransportTimeout,
			"APIConnectionError": TransportUnavailable, "SomethingElse": TransportUnavailable,
		}
		for name, expected in cases.items():
			error = type(name, (Exception,), {})("boom " + SECRET)
			fake = self.fake_litellm(raises=error)
			with patch.dict(sys.modules, {"litellm": fake}):
				with self.assertRaises(expected) as ctx:
					self.transport()(SYSTEMONE_PAYLOAD)
			self.assertNotIn(SECRET, str(ctx.exception))
		rate = self.fake_litellm(raises=type("RateLimitError", (Exception,), {})())
		with patch.dict(sys.modules, {"litellm": rate}):
			# A rate limit is a status, not an exception, so the backend reports RATE_LIMITED.
			self.assertEqual(self.transport()(SYSTEMONE_PAYLOAD), (429, {}))
