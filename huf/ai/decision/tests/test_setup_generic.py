"""DB-backed tests for the generic model add (catalog key or custom endpoint)."""

from __future__ import annotations

import json
import uuid
from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision.api import setup as setup_api

SECRET = "sk-test-secret-" + uuid.uuid4().hex


class TestSetupGeneric(FrappeTestCase):
	def tearDown(self):
		# setup_deployment commits, so the providers it makes outlive the test rollback.
		from huf.ai.decision.tests.test_api_setup import _purge_provider

		frappe.set_user("Administrator")
		token = self.model_id.split("-", 1)[1]
		for name in frappe.get_all("AI Provider", filters=[["name", "like", f"%{token}%"]], pluck="name"):
			_purge_provider(name)
		super().tearDown()

	def setUp(self):
		frappe.set_user("Administrator")
		self.model_id = "wizard-" + uuid.uuid4().hex[:8]
		self.custom = {
			"label": "Wizard " + self.model_id,
			"adapter_id": "structured_llm",
			"wire_protocol": "systemone",
			"base_url": "https://decider.example.test",
			"endpoint_path": "/v1/systemone",
			"provider_model_id": self.model_id,
			"auth_choice": "key",
			"capabilities": {"supports_select": 1, "supports_judge": 1, "supports_score": 0},
		}

	def _run(self):
		with mock.patch.object(setup_api, "is_runtime_enabled", return_value=False):
			return setup_api.setup_deployment(
				catalog_key="custom/system-one", custom=self.custom, api_key=SECRET
			)

	def test_custom_endpoint_is_created_disabled_and_idempotent(self):
		first = self._run()
		second = self._run()
		self.assertEqual(first["deployment"], second["deployment"])
		self.assertEqual(first["decision_model"], second["decision_model"])
		self.assertEqual(first["test"]["status"], "skipped")
		self.assertEqual(frappe.db.get_value("Decision Deployment", first["deployment"], "enabled"), 0)

	def test_key_is_never_returned(self):
		out = self._run()
		self.assertNotIn(SECRET, json.dumps(out, default=str))

	def test_missing_key_is_a_plain_error(self):
		with self.assertRaises(frappe.ValidationError):
			setup_api.setup_deployment(catalog_key="custom/system-one", custom=self.custom)

	def test_optional_key_entry_requires_an_explicit_choice(self):
		self.custom.pop("auth_choice")
		with self.assertRaises(frappe.ValidationError):
			setup_api.setup_deployment(catalog_key="custom/system-one", custom=self.custom, api_key=SECRET)

	def test_no_key_choice_saves_without_a_key_and_ignores_a_sent_key(self):
		self.custom["auth_choice"] = "none"
		with mock.patch.object(setup_api, "is_runtime_enabled", return_value=False):
			out = setup_api.setup_deployment(catalog_key="custom/system-one", custom=self.custom, api_key=SECRET)
		self.assertNotIn(SECRET, json.dumps(out, default=str))
		provider = frappe.get_doc("AI Provider", out["provider"])
		self.assertEqual(provider.is_local_llm, 1)
		self.assertNotEqual(provider.get_password("api_key", raise_exception=False), SECRET)

	def test_required_key_entry_rejects_no_key_choice(self):
		with self.assertRaises(frappe.ValidationError):
			setup_api.setup_deployment(catalog_key="openai/gpt-6-luna", custom={"label": "x", "auth_choice": "none"})

	def test_catalog_declares_auth_modes(self):
		rows = {e["key"]: e for e in setup_api.get_setup_catalog(detailed=1)["entries"]}
		for key in ("custom/system-one", "custom/openai-decisions", "vllm/hosted", "litellm/proxy", "litellm/proxy-decisions"):
			self.assertEqual(rows[key]["auth"], "optional", key)
		self.assertEqual(rows["openai/gpt-6-luna"]["auth"], "needs_key")
		self.assertEqual(rows["laya/english"]["auth"], "none")
		self.assertNotIn("System One)", rows["litellm/proxy-decisions"]["label"])

	def test_legacy_flat_catalog_keeps_its_shape(self):
		rows = setup_api.get_setup_catalog()
		self.assertTrue(rows)
		for r in rows:
			self.assertTrue({"provider_brand", "model_name", "canonical_model", "provider_ready"} <= set(r))

	def test_overview_lists_custom_entries_transports_and_backends(self):
		data = setup_api.get_setup_catalog(detailed=1)
		keys = {e["key"] for e in data["entries"]}
		self.assertTrue({"custom/system-one", "custom/openai-decisions"} <= keys)
		self.assertTrue(data["transports"])
		self.assertIn("fake", {b["adapter_id"] for b in data["backends"]})

	def test_non_admin_denied(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			setup_api.get_setup_catalog(detailed=1)
