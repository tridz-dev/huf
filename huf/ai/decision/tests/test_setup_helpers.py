"""Pure unit tests for the generic model-add helpers (no site needed)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from huf.ai.decision.api.setup_helpers import (
	custom_template_entries,
	friendly_probe_message,
	normalize_catalog_entry,
	slugify,
	spec_namespace,
	validate_spec,
)

TRANSPORTS = {"systemone": True, "openai_decisions": True, "litellm_sdk": False}
ADAPTERS = {"jev_system_one", "structured_llm", "local_rules", "fake"}


def _spec(**over):
	base = {
		"label": "Clef Flash",
		"adapter_id": "structured_llm",
		"wire_protocol": "openai_decisions",
		"provider_model_id": "clef-flash",
		"endpoint_path": "/v1/decisions",
		"default_base_url": "https://example.test",
		"needs": ["api_key", "base_url"],
		"capabilities": {},
	}
	base.update(over)
	return base


class TestNormalize(unittest.TestCase):
	def test_contract_entry_dict(self):
		row = normalize_catalog_entry(
			{
				"key": "cloudflare/clef",
				"label": "Clef",
				"vendor": "Cloudflare",
				"family": "Clef",
				"adapter_id": "structured_llm",
				"wire_protocol": "openai_decisions",
				"provider_model_id": "clef",
				"endpoint_path": "/v1/decisions",
				"needs": ["api_key"],
				"source": "hook",
			},
			brand_options={"openai", "other"},
		)
		self.assertEqual(row["key"], "cloudflare/clef")
		self.assertEqual(row["provider_brand"], "other")
		self.assertEqual(row["source"], "hook")

	def test_legacy_entry(self):
		legacy = SimpleNamespace(
			provider_brand="opencode-zen",
			model_name="jev-1.13",
			canonical_model="Jev 1.13",
			model_family="Jev",
			model_class="System One",
			wire_protocol="systemone",
			endpoint_path="/v1/systemone",
			base_url="https://x.test",
		)
		row = normalize_catalog_entry(legacy)
		self.assertEqual(row["key"], "opencode-zen/jev-1.13")
		self.assertEqual(row["adapter_id"], "jev_system_one")
		self.assertEqual(row["provider_model_id"], "jev-1.13")

	def test_custom_templates_cover_both_wires(self):
		wires = {r["wire_protocol"] for r in custom_template_entries()}
		self.assertEqual(wires, {"systemone", "openai_decisions"})

	def test_namespace_falls_back_to_label(self):
		ns = spec_namespace(_spec(provider_model_id=""))
		self.assertEqual(ns.model_name, "clef-flash")


class TestValidate(unittest.TestCase):
	def check(self, spec, has_key=True):
		return validate_spec(spec, transports=TRANSPORTS, adapters=ADAPTERS, has_key=has_key)

	def test_ok(self):
		self.assertEqual(self.check(_spec()), [])

	def test_unknown_and_unavailable_wire(self):
		self.assertTrue(self.check(_spec(wire_protocol="nope")))
		self.assertTrue(self.check(_spec(wire_protocol="litellm_sdk")))

	def test_missing_key_base_url_model_id(self):
		self.assertTrue(self.check(_spec(), has_key=False))
		self.assertTrue(self.check(_spec(default_base_url="")))
		self.assertTrue(self.check(_spec(provider_model_id="")))

	def test_path_must_start_with_slash(self):
		self.assertTrue(self.check(_spec(endpoint_path="v1/x")))

	def test_unknown_adapter(self):
		self.assertTrue(self.check(_spec(adapter_id="ghost")))

	def test_local_adapter_needs_no_wire_or_key(self):
		self.assertEqual(
			self.check(
				_spec(adapter_id="local_rules", wire_protocol="", provider_model_id="", needs=[]),
				has_key=False,
			),
			[],
		)


class TestMessages(unittest.TestCase):
	def test_messages_have_no_provider_text(self):
		self.assertIn("Connected", friendly_probe_message("success", None))
		self.assertIn("Decision Runtime is off", friendly_probe_message("skipped", None))
		self.assertIn("API key", friendly_probe_message("failed", "provider_auth"))
		self.assertTrue(friendly_probe_message("failed", "weird"))

	def test_slugify(self):
		self.assertEqual(slugify(" Clef / Flash! "), "clef-flash")


if __name__ == "__main__":
	unittest.main()


class TestSetupCopyAndCatalogFields(unittest.TestCase):
	def test_provider_unavailable_code_has_plain_message(self):
		msg = friendly_probe_message("failed", "DECISION_PROVIDER_UNAVAILABLE")
		self.assertNotIn("DECISION_", msg)
		self.assertIn("API key", msg)

	def test_catalog_notes_and_enabled_pass_through(self):
		entry = SimpleNamespace(
			key="x/y", label="Y", vendor="X", family="X", adapter_id="structured_llm", wire_protocol="systemone",
			default_base_url=None, endpoint_path="/p", provider_model_id="y", capabilities={}, pricing=None,
			docs_url=None, needs=["api_key"], source="builtin", enabled=False, notes="Check this", verification="unverified",
		)
		row = normalize_catalog_entry(entry)
		self.assertIs(row["enabled"], False)
		self.assertEqual(row["notes"], "Check this")
		self.assertEqual(row["verification"], "unverified")

	def test_custom_templates_carry_catalog_fields(self):
		for row in custom_template_entries():
			self.assertTrue(row["enabled"])
			self.assertIsNone(row["notes"])
