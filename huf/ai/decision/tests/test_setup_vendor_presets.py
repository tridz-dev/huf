"""Vendor presets created through ``setup_deployment`` (the wizard's create path), probed against a stub server.

Laya, Clef, Clef Flash and GPT-6 Luna are added purely from their catalogue entry plus a base URL
(and a key where the entry needs one). The probe runs through the real loader, backend and
transport; only the HTTP peer is a local stub. Laya's wire is the System One shape from
``docs.litellm.ai/docs/decisions`` (``laya/english|multilingual|typed-decisions``); the exact
request fields for Laya are unverified and mirror the generic System One stub.
"""

from __future__ import annotations

import json
import uuid
from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision.api import setup as setup_api
from huf.ai.decision.tests.mock_server.server import MockDecisionServer
from huf.ai.decision.tests.test_api_setup import _purge_provider

SECRET = "sk-vendor-preset-" + uuid.uuid4().hex

# catalog key, wire, path, needs a key
PRESETS = (
	("laya/english", "systemone", "/v1/systemone", False),
	("laya/multilingual", "systemone", "/v1/systemone", False),
	("laya/typed-decisions", "systemone", "/v1/systemone", False),
	("cloudflare/clef", "systemone", "/v1/systemone", True),
	("cloudflare/clef-flash", "systemone", "/v1/systemone", True),
	("openai/gpt-6-luna", "openai_decisions", "/v1/decisions", True),
)


class TestSetupVendorPresets(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.suffix = uuid.uuid4().hex[:8]
		self.server = MockDecisionServer(api_keys={SECRET}).start()
		self.addCleanup(self.server.stop)
		# a keyless self-hosted peer accepts a request only when no credential is presented
		self.open_server = MockDecisionServer(api_keys={""}).start()
		self.addCleanup(self.open_server.stop)
		self.providers: list[str] = []

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in self.providers:
			_purge_provider(name)
		super().tearDown()

	def _create(self, key, needs_key, *, enabled=True):
		# AI Model names are global per provider model id, and a shared site may already hold the
		# real preset (set up on another provider), so give each test run its own model id.
		model_id = f"{key.split('/', 1)[1]}-{self.suffix}"
		custom = {"label": f"Preset {key} {self.suffix}", "base_url": (self.server if needs_key else self.open_server).base_url, "provider_model_id": model_id}
		with mock.patch.object(setup_api, "is_runtime_enabled", return_value=enabled):
			out = setup_api.setup_deployment(
				catalog_key=key, custom=custom, api_key=SECRET if needs_key else None
			)
		self.providers.append(out["provider"])
		return out

	def test_each_preset_is_created_from_the_catalogue_and_probes_green(self):
		for key, wire, path, needs_key in PRESETS:
			with self.subTest(key=key):
				before = len((self.server if needs_key else self.open_server).requests)
				out = self._create(key, needs_key)
				self.assertEqual(out["test"]["status"], "success", out["test"])
				dep = frappe.get_doc("Decision Deployment", out["deployment"])
				self.assertEqual(dep.wire_protocol, wire)
				self.assertEqual(dep.endpoint_path, path)
				self.assertEqual(dep.enabled, 1)
				seen = (self.server if needs_key else self.open_server).requests[before:]
				self.assertTrue(seen, "the probe never reached the stub")
				self.assertEqual(seen[-1].path, path)
				self.assertNotIn(SECRET, json.dumps(out, default=str))

	def test_laya_is_keyless_and_sends_no_credentials(self):
		out = self._create("laya/english", False)
		self.assertEqual(out["test"]["status"], "success", out["test"])
		provider = frappe.get_doc("AI Provider", out["provider"])
		self.assertEqual(provider.is_local_llm, 1)
		self.assertNotEqual(provider.get_password("api_key", raise_exception=False), SECRET)
		lowered = {k.lower(): v for k, v in self.open_server.requests[-1].headers.items()}
		self.assertNotIn("authorization", lowered)
		self.assertEqual(self.server.requests, [])

	def test_keyless_provider_is_not_reported_as_a_saved_key(self):
		from huf.ai.decision.api import setup_helpers

		real_get_all = frappe.get_all

		def only_local(doctype, *args, **kwargs):
			if doctype == "AI Provider":
				return [frappe._dict(name="KeylessLocal", api_key="not-needed", is_local_llm=1)]
			return real_get_all(doctype, *args, **kwargs)

		with mock.patch.object(setup_helpers.frappe, "get_all", only_local):
			rows = {r["key"]: r for r in setup_helpers._catalog_rows()}
		self.assertFalse(rows["laya/english"]["provider_ready"])
		self.assertIn("KeylessLocal", rows["laya/english"]["providers"])

	def test_presets_are_idempotent(self):
		first = self._create("cloudflare/clef-flash", True)
		second = self._create("cloudflare/clef-flash", True)
		self.assertEqual(first["deployment"], second["deployment"])
