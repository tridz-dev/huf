"""Contract catalog: built-in data, hook merging, lint."""

import unittest
from unittest.mock import patch

from huf import hooks_decision
from huf.ai.decision import catalog
from huf.ai.decision.catalog import CatalogEntry, entry_from_dict, get_catalog_entry, list_catalog
from huf.ai.decision.catalog.builtin import BUILTIN_ENTRIES
from huf.ai.decision.catalog.lint import lint_catalog

BACKENDS = {"jev_system_one": "x", "fake": "y"}
REQUIRED = {
	"typesafe/jev-latest", "perplexity/pplx-decider-v1-27b", "openai/gpt-6-luna", "cloudflare/clef", "cloudflare/clef-flash",
	"gemini/gemini-decision-1", "azure_ai/microsoft-decision-1", "openrouter/typesafe-jev-1.14", "laya/english", "vllm/hosted",
	"litellm/proxy", "custom/system-one", "custom/openai-decisions",
}
HOOK_ENTRY = {
	"key": "acme/decider", "label": "Acme", "vendor": "Acme", "family": "Acme", "adapter_id": "jev_system_one",
	"wire_protocol": "systemone", "endpoint_path": "/v1/systemone", "provider_model_id": "acme-1", "needs": ["api_key"],
}


def hook_returning(rows):
	with patch.object(catalog, "_hook_dicts", return_value=rows):
		return list_catalog()


class TestBuiltin(unittest.TestCase):
	def test_entries(self):
		entries = list_catalog()
		keys = [e.key for e in entries]
		self.assertEqual(len(keys), len(set(keys)))
		self.assertTrue(REQUIRED <= set(keys))
		self.assertTrue(all(isinstance(e, CatalogEntry) for e in entries))
		self.assertEqual({e.key for e in entries if e.source == "builtin"}, {row["key"] for row in BUILTIN_ENTRIES})
		self.assertTrue(all(e.source == "seed" and not e.enabled for e in entries if e.source != "builtin"))
		self.assertFalse([k for k in keys if "bedrock" in k])

	def test_verification_labels(self):
		self.assertEqual(get_catalog_entry("opencode-zen/jev-1.13").verification, "documented")
		self.assertEqual(get_catalog_entry("custom/system-one").verification, "unverified")
		self.assertEqual(get_catalog_entry("cloudflare/clef-flash").verification, "verified")
		self.assertIsNone(get_catalog_entry("nope/none"))

	def test_unverified_urls_not_guessed(self):
		self.assertIsNone(get_catalog_entry("cloudflare/clef").default_base_url)
		self.assertIsNone(get_catalog_entry("cloudflare/clef").pricing)

	def test_lint_clean_against_real_hooks(self):
		backends = {**BACKENDS}
		errors = lint_catalog(backends=backends, transports=hooks_decision.huf_decision_transports)
		self.assertEqual(errors, [])

	def test_lint_reports_each_error(self):
		bad = [
			entry_from_dict({**HOOK_ENTRY, "adapter_id": "nope"}, source="hook"),
			entry_from_dict({**HOOK_ENTRY, "key": "acme/b", "wire_protocol": "nope"}, source="hook"),
			entry_from_dict({**HOOK_ENTRY, "key": "acme/c", "endpoint_path": "v1"}, source="hook"),
			entry_from_dict({**HOOK_ENTRY, "key": "bedrock/x", "vendor": "Bedrock"}, source="hook"),
			entry_from_dict(HOOK_ENTRY, source="hook"),
			entry_from_dict(HOOK_ENTRY, source="hook"),
		]
		text = "\n".join(lint_catalog(bad, backends=BACKENDS, transports=hooks_decision.huf_decision_transports))
		for fragment in ("adapter 'nope'", "transport 'nope'", "must start with '/'", "Bedrock", "duplicate key"):
			self.assertIn(fragment, text)


class TestHookMerge(unittest.TestCase):
	def test_hook_entry_merged(self):
		found = {e.key: e for e in hook_returning([HOOK_ENTRY])}
		self.assertEqual(found["acme/decider"].source, "hook")

	def test_hook_cannot_override_builtin(self):
		found = {e.key: e for e in hook_returning([{**HOOK_ENTRY, "key": "cloudflare/clef", "label": "Evil"}])}
		self.assertEqual(found["cloudflare/clef"].source, "builtin")
		self.assertNotEqual(found["cloudflare/clef"].label, "Evil")

	def test_invalid_entries_skipped(self):
		rows = [{"key": "bad key"}, {**HOOK_ENTRY, "needs": ["password"]}, "text", {**HOOK_ENTRY, "wire_protocol": ""}, HOOK_ENTRY]
		with patch("frappe.log_error"):
			keys = [e.key for e in hook_returning(rows) if e.source == "hook"]
		self.assertEqual(keys, ["acme/decider"])

	def test_seed_entries_merged_when_module_present(self):
		seed = {**HOOK_ENTRY, "key": "seed/one", "enabled": False, "notes": "unverified"}
		with patch.object(catalog, "_seed_dicts", return_value=[seed]):
			entry = {e.key: e for e in list_catalog()}["seed/one"]
		self.assertEqual((entry.source, entry.enabled, entry.notes), ("seed", False, "unverified"))

	def test_hook_loader_survives_failing_callable(self):
		with patch("frappe.get_installed_apps", return_value=["x"]), patch("frappe.get_hooks", return_value=["no.such.fn"]), patch("frappe.log_error"):
			self.assertTrue(list_catalog())

	def test_declared_hook_resolves(self):
		self.assertEqual(hooks_decision.huf_decision_catalog, ["huf.ai.decision.catalog.builtin.hook_entries"])
		self.assertEqual(len(BUILTIN_ENTRIES), len([e for e in list_catalog() if e.source == "builtin"]))


class TestEntryValidation(unittest.TestCase):
	def test_capabilities_normalized(self):
		entry = entry_from_dict({**HOOK_ENTRY, "capabilities": {"supports_select": True}}, source="hook")
		self.assertEqual(len(entry.capabilities), 6)
		self.assertTrue(entry.capabilities["supports_select"])
		self.assertFalse(entry.capabilities["supports_score"])
