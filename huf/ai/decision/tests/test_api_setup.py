"""Frappe integration tests for huf.ai.decision.api setup functions (T2A.13).

Covers: get_setup_catalog, setup_deployment, test_deployment. Uses the built-in "fake"
backend (zero network) and mocked transports for test_deployment probes. Acceptance:
- setup_deployment idempotently creates AI Model (Decision) + Class/Family/Model + Deployment
- Deployment enabled only if probe passes; if it fails, saved disabled with error
- test_deployment sends one judge probe, updates health_status/last_healthcheck
- Returns status+latency; never leaks the key or raw provider errors
- All functions require decision.admin
"""

from __future__ import annotations

import json
import uuid
from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision import api
from huf.ai.decision.tests._helpers import purge_class_fixtures_if_setup_failed, purge_class_users
from huf.ai.decision.types import DecisionStatus
from huf.testing.factories import make_user


def _make_user_unthrottled(*args, **kwargs):
	"""make_user with throttle_user_creation bypassed (see test_api.py)."""
	previous = frappe.flags.in_import
	frappe.flags.in_import = True
	try:
		from huf.testing.factories import make_user as make_user_impl
		return make_user_impl(*args, **kwargs)
	finally:
		frappe.flags.in_import = previous


def _purge_deployment(name: str) -> None:
	"""Delete a deployment and the Decision Model it leaves with no other deployment."""
	model = frappe.db.get_value("Decision Deployment", name, "decision_model")
	frappe.delete_doc("Decision Deployment", name, force=True, ignore_permissions=True)
	if model and not frappe.db.exists("Decision Deployment", {"decision_model": model}):
		family = frappe.db.get_value("Decision Model", model, "family")
		frappe.delete_doc("Decision Model", model, force=True, ignore_permissions=True, ignore_missing=True)
		_purge_orphan_family(family)


def _purge_orphan_family(family: str | None) -> None:
	"""Delete a Decision Model Family (and its class) once no model uses it."""
	if not family or frappe.db.exists("Decision Model", {"family": family}):
		return
	model_class = frappe.db.get_value("Decision Model Family", family, "model_class")
	frappe.delete_doc("Decision Model Family", family, force=True, ignore_permissions=True, ignore_missing=True)
	if model_class and not frappe.db.exists("Decision Model Family", {"model_class": model_class}):
		frappe.delete_doc("Decision Model Class", model_class, force=True, ignore_permissions=True, ignore_missing=True)


def _purge_ai_model(model_name: str) -> None:
	"""Remove an AI Model (and deployments on it) left behind by an earlier committed run.

	setup_deployment commits, and AI Model.model_name is globally unique, so a prior run's
	row bound to a since-discarded test provider would otherwise make the next run conflict.
	"""
	for dep in frappe.get_all("Decision Deployment", filters={"ai_model": model_name}, pluck="name"):
		_purge_deployment(dep)
	if frappe.db.exists("AI Model", model_name):
		frappe.delete_doc("AI Model", model_name, force=True, ignore_permissions=True)


def _purge_provider(provider_name: str) -> None:
	"""Delete a test AI Provider plus the AI Models and deployments bound to it.

	setup_deployment commits, so rows it creates outlive FrappeTestCase's rollback and
	would leak into later runs (a leftover keyed provider flips catalog readiness).
	"""
	for model in frappe.get_all("AI Model", filters={"provider": provider_name}, pluck="name"):
		_purge_ai_model(model)
	for dep in frappe.get_all("Decision Deployment", filters={"provider": provider_name}, pluck="name"):
		_purge_deployment(dep)
	if frappe.db.exists("AI Provider", provider_name):
		frappe.delete_doc("AI Provider", provider_name, force=True, ignore_permissions=True)
	frappe.db.commit()


class TestGetSetupCatalog(FrappeTestCase):
	"""Tests for get_setup_catalog()."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")

		# Create providers with and without keys
		suffix = uuid.uuid4().hex[:8]
		cls.provider_with_key = frappe.get_doc({
			"doctype": "AI Provider",
			"provider_name": f"TestProviderWithKey{suffix}",
			"provider_brand": "opencode-zen",
			"api_key": "test-secret-key",
		}).insert(ignore_permissions=True)

		provider_without_key_doc = frappe.get_doc({
			"doctype": "AI Provider",
			"provider_name": f"TestProviderWithoutKey{suffix}",
			"provider_brand": "openrouter",
			"api_key": "",
		})
		provider_without_key_doc.flags.ignore_mandatory = True
		provider_without_key_doc.flags.ignore_validate = True
		cls.provider_without_key = provider_without_key_doc.insert(ignore_permissions=True)

		cls.admin_user = _make_user_unthrottled(roles=("Huf Manager",)).email
		cls.non_admin_user = _make_user_unthrottled(roles=()).email

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		purge_class_users(cls)
		# Sibling classes commit, so these two providers would otherwise outlive the run.
		frappe.set_user("Administrator")
		for provider in (cls.provider_with_key, cls.provider_without_key):
			_purge_provider(provider.name)

	def test_get_setup_catalog_requires_admin(self):
		"""get_setup_catalog requires decision.admin."""
		frappe.set_user(self.non_admin_user)
		with self.assertRaises(frappe.PermissionError):
			api.get_setup_catalog()

	def test_get_setup_catalog_lists_entries(self):
		"""get_setup_catalog returns catalog entries."""
		frappe.set_user(self.admin_user)
		result = api.get_setup_catalog()

		self.assertIsInstance(result, list)
		self.assertGreater(len(result), 0)

		# Every entry should have required fields
		for entry in result:
			self.assertIn("provider_brand", entry)
			self.assertIn("model_name", entry)
			self.assertIn("canonical_model", entry)
			self.assertIn("model_family", entry)
			self.assertIn("wire_protocol", entry)
			self.assertIn("provider_ready", entry)

	def test_get_setup_catalog_marks_ready(self):
		"""get_setup_catalog marks providers with keys as ready."""
		frappe.set_user(self.admin_user)
		# Readiness is computed per brand from every AI Provider on the site, so pin the
		# provider list to this class's own rows: other keyed providers must not matter.
		real_get_all = frappe.get_all
		own = {self.provider_with_key.name, self.provider_without_key.name}

		def scoped_get_all(doctype, *args, **kwargs):
			rows = real_get_all(doctype, *args, **kwargs)
			if doctype == "AI Provider":
				rows = [r for r in rows if r["name"] in own]
			return rows

		with mock.patch("huf.ai.decision.api.setup_helpers.frappe.get_all", side_effect=scoped_get_all):
			result = api.get_setup_catalog()

		# Find entries for our test providers
		with_key_entries = [e for e in result if e["provider_brand"] == "opencode-zen"]
		without_key_entries = [e for e in result if e["provider_brand"] == "openrouter"]

		# With-key provider should be marked ready
		if with_key_entries:
			self.assertTrue(any(e["provider_ready"] for e in with_key_entries),
				"At least one entry for opencode-zen should be ready")

		# Without-key provider should not be marked ready
		self.assertTrue(without_key_entries)
		if without_key_entries:
			self.assertFalse(any(e["provider_ready"] for e in without_key_entries),
				"Entries for openrouter without key should not all be ready")


class TestSetupDeployment(FrappeTestCase):
	"""Tests for setup_deployment()."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.addClassCleanup(purge_class_fixtures_if_setup_failed, cls)

		cls._prev_kill_switch = frappe.db.get_single_value("Agent Settings", "decision_runtime_enabled")
		frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", 1)

		suffix = uuid.uuid4().hex[:8]
		cls.suffix = suffix

		cls.provider = frappe.get_doc({
			"doctype": "AI Provider",
			"provider_name": f"TestSetupProvider{suffix}",
			"provider_brand": "opencode-zen",
			"api_key": "test-key-for-setup",
		}).insert(ignore_permissions=True)

		cls.openrouter_provider = frappe.get_doc({
			"doctype": "AI Provider",
			"provider_name": f"TestSetupOpenRouter{suffix}",
			"provider_brand": "openrouter",
			"api_key": "test-openrouter-key",
		}).insert(ignore_permissions=True)

		# jev-1.13-free is owned by the seeded OpenCodeZen provider; these tests use
		# catalog entries no seed claims, owned by this class's own providers.
		_purge_ai_model("jev-1.13")
		_purge_ai_model("typesafe/jev-1.13")

		cls.admin_user = _make_user_unthrottled(roles=("Huf Manager",)).email
		cls.non_admin_user = _make_user_unthrottled(roles=()).email

	@classmethod
	def tearDownClass(cls):
		purge_class_users(cls)
		super().tearDownClass()
		frappe.set_user("Administrator")
		for name in (cls.provider.name, cls.openrouter_provider.name):
			_purge_provider(name)
		if hasattr(cls, "_prev_kill_switch"):
			frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", cls._prev_kill_switch)
			frappe.db.commit()

	@mock.patch("huf.ai.decision.api.setup.test_deployment")
	def test_setup_deployment_uses_chosen_catalog_entry(self, mock_probe):
		"""Picking OpenRouter produces an OpenRouter deployment, not the OpenCode Zen one."""
		frappe.set_user(self.admin_user)
		mock_probe.return_value = {"status": "success", "latency_ms": 1, "error_code": None}

		result = api.setup_deployment(self.openrouter_provider.name, "typesafe/jev-1.13")

		self.assertNotEqual(result["deployment"], "jev-1-13-opencode-zen")
		self.assertNotEqual(result["ai_model"], "jev-1.13-free")

		ai_model = frappe.get_doc("AI Model", result["ai_model"])
		self.assertEqual(ai_model.model_name, "typesafe/jev-1.13")
		self.assertEqual(ai_model.provider, self.openrouter_provider.name)
		self.assertIn("Decision", ai_model.modalities)

		dep = frappe.get_doc("Decision Deployment", result["deployment"])
		self.assertEqual(dep.ai_model, "typesafe/jev-1.13")
		self.assertEqual(dep.provider, self.openrouter_provider.name)
		self.assertEqual(dep.provider_model_id, "typesafe/jev-1.13")
		self.assertEqual(dep.endpoint_path, "/api/v1/systemone")
		self.assertEqual(dep.enabled, 1)
		mock_probe.assert_called_once_with(result["deployment"])

	def test_setup_deployment_rejects_ai_model_owned_by_other_provider(self):
		"""An AI Model already bound to another provider is not silently reused."""
		frappe.set_user(self.admin_user)
		if not frappe.db.exists("AI Model", "jev-1.13-free"):
			self.skipTest("seeded jev-1.13-free AI Model not present")
		with self.assertRaises(frappe.ValidationError):
			api.setup_deployment(self.provider.name, "jev-1.13-free")

	def test_setup_deployment_requires_admin(self):
		"""setup_deployment requires decision.admin."""
		frappe.set_user(self.non_admin_user)
		with self.assertRaises(frappe.PermissionError):
			api.setup_deployment(self.provider.name, "jev-1.13-free")

	@mock.patch("huf.ai.decision.ops.deployment_loader.load_chain")
	def test_setup_deployment_idempotent(self, mock_load_chain):
		"""setup_deployment is idempotent."""
		frappe.set_user(self.admin_user)

		# Mock a successful probe
		from huf.ai.decision.types import DecisionIdentity, DecisionResponse, DecisionStatus
		mock_chain = mock.MagicMock()
		mock_chain.requested_identity = DecisionIdentity(
			model_class="System One",
			model_family="Jev",
			canonical_model="Jev 1.13",
			canonical_version="1.13",
			provider="OpenCodeZen",
			deployment="jev-1-13-opencode-zen",
			provider_model_id="jev-1.13-free",
		)
		mock_chain.candidates = [mock.MagicMock()]
		mock_load_chain.return_value = mock_chain

		# Mock runtime.evaluate_deployment_chain
		mock_response = DecisionResponse(
			status=DecisionStatus.SUCCESS,
			identity=mock_chain.requested_identity,
			requested_identity=mock_chain.requested_identity,
			answers={},
		)

		with mock.patch("huf.ai.decision.api.setup.DecisionRuntime") as mock_runtime_class:
			mock_runtime = mock.MagicMock()
			mock_runtime.evaluate_deployment_chain.return_value = mock_response
			mock_runtime_class.return_value = mock_runtime

			# First call
			result1 = api.setup_deployment(self.provider.name, "jev-1.13")
			self.assertIn("deployment", result1)
			self.assertIn("ai_model", result1)
			self.assertIn("probe", result1)
			deployment_name_1 = result1["deployment"]

			# Second call should return the same deployment
			result2 = api.setup_deployment(self.provider.name, "jev-1.13")
			self.assertEqual(result1["deployment"], result2["deployment"])
			self.assertEqual(result1["ai_model"], result2["ai_model"])

	def test_setup_deployment_invalid_catalog(self):
		"""setup_deployment validates catalog entry exists."""
		frappe.set_user(self.admin_user)

		with self.assertRaises(frappe.ValidationError):
			api.setup_deployment(self.provider.name, "nonexistent-model")


class TestTestDeployment(FrappeTestCase):
	"""Tests for test_deployment()."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")

		cls._prev_kill_switch = frappe.db.get_single_value("Agent Settings", "decision_runtime_enabled")
		frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", 1)

		suffix = uuid.uuid4().hex[:8]
		cls.suffix = suffix

		cls.provider = frappe.get_doc({
			"doctype": "AI Provider",
			"provider_name": f"TestProbeProvider{suffix}",
			"provider_brand": "opencode-zen",
			"api_key": "test-probe-key",
		}).insert(ignore_permissions=True)

		cls.ai_model = frappe.get_doc({
			"doctype": "AI Model",
			"model_name": f"test-probe-model-{suffix}",
			"provider": cls.provider.name,
			"modalities": "Decision",
		}).insert(ignore_permissions=True)

		cls.model_class = frappe.get_doc({
			"doctype": "Decision Model Class",
			"class_key": f"test_probe_class_{suffix}",
			"class_name": "Test Probe Class",
			"enabled": 1,
		}).insert(ignore_permissions=True)

		cls.family = frappe.get_doc({
			"doctype": "Decision Model Family",
			"family_key": f"test_probe_family_{suffix}",
			"family_name": "Test Probe Family",
			"adapter_id": "fake",
			"model_class": cls.model_class.name,
			"enabled": 1,
		}).insert(ignore_permissions=True)

		cls.decision_model = frappe.get_doc({
			"doctype": "Decision Model",
			"model_key": f"test-probe-model-key-{suffix}",
			"model_name": "Test Probe Model",
			"family": cls.family.name,
			"canonical_version": "1.0",
			"enabled": 1,
		}).insert(ignore_permissions=True)

		cls.deployment = frappe.get_doc({
			"doctype": "Decision Deployment",
			"deployment_key": f"test-probe-deployment-{suffix}",
			"deployment_name": "Test Probe Deployment",
			"decision_model": cls.decision_model.name,
			"ai_model": cls.ai_model.name,
			"provider": cls.provider.name,
			"provider_model_id": f"test-model-{suffix}",
			"wire_protocol": "systemone",
			"enabled": 1,
		}).insert(ignore_permissions=True)

		cls.admin_user = _make_user_unthrottled(roles=("Huf Manager",)).email
		cls.non_admin_user = _make_user_unthrottled(roles=()).email

	@classmethod
	def tearDownClass(cls):
		purge_class_users(cls)
		super().tearDownClass()
		frappe.set_user("Administrator")
		_purge_provider(cls.provider.name)
		_purge_orphan_family(cls.family.name)
		if hasattr(cls, "_prev_kill_switch"):
			frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", cls._prev_kill_switch)
			frappe.db.commit()

	def test_test_deployment_requires_admin(self):
		"""test_deployment requires decision.admin."""
		frappe.set_user(self.non_admin_user)
		with self.assertRaises(frappe.PermissionError):
			api.test_deployment(self.deployment.name)

	def test_test_deployment_off_throws_without_probe(self):
		"""With the kill switch Off, test_deployment refuses and makes no backend call."""
		frappe.set_user(self.admin_user)
		frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", 0)
		try:
			with mock.patch("huf.ai.decision.api.setup.DecisionRuntime") as runtime:
				with self.assertRaises(frappe.ValidationError):
					api.test_deployment(self.deployment.name)
				runtime.assert_not_called()
		finally:
			frappe.db.set_single_value("Agent Settings", "decision_runtime_enabled", 1)

	def test_test_deployment_success(self):
		"""test_deployment updates health_status on completion."""
		frappe.set_user(self.admin_user)

		# Call test_deployment and check basic behavior (it will fail with the test setup,
		# but we verify the health_status is updated)
		result = api.test_deployment(self.deployment.name)

		# We expect this to either succeed or fail, but the important thing is the
		# health_status and last_healthcheck are updated
		self.assertIn("status", result)
		self.assertIn("error_code", result)
		self.assertIn("latency_ms", result)
		self.assertGreaterEqual(result["latency_ms"], 0)

		# Check that health_status was updated
		deployment_doc = frappe.get_doc("Decision Deployment", self.deployment.name)
		self.assertIn(deployment_doc.health_status, ["healthy", "unhealthy"])
		self.assertIsNotNone(deployment_doc.last_healthcheck)

	def test_test_deployment_failure(self):
		"""test_deployment marks deployment unhealthy on failure."""
		frappe.set_user(self.admin_user)

		# The "fake" adapter's backend defaults to DecisionStatus.SUCCESS, so force a
		# failure response from it directly rather than relying on the probe itself
		# breaking -- a broken probe is a bug (see FX4), not a way to test this path.
		from huf.ai.decision.backends.fake import FakeDecisionBackend

		real_init = FakeDecisionBackend.__init__

		def failing_init(self, *args, **kwargs):
			kwargs["status"] = DecisionStatus.FAILED
			real_init(self, *args, **kwargs)

		with mock.patch.object(FakeDecisionBackend, "__init__", failing_init):
			result = api.test_deployment(self.deployment.name)

		self.assertEqual(result["status"], "failed")
		self.assertIsNotNone(result["error_code"])
		self.assertIn("latency_ms", result)

		# Check that health_status was updated to unhealthy
		deployment_doc = frappe.get_doc("Decision Deployment", self.deployment.name)
		self.assertEqual(deployment_doc.health_status, "unhealthy")
		self.assertIsNotNone(deployment_doc.last_healthcheck)

	def test_test_deployment_no_key_leak(self):
		"""test_deployment never leaks the API key or raw provider errors."""
		frappe.set_user(self.admin_user)

		result = api.test_deployment(self.deployment.name)

		# Ensure error_code is a safe code, never raw provider error
		# Valid codes from test_deployment
		self.assertIn(result["error_code"], [
			None,  # Success
			"DEPLOYMENT_UNAVAILABLE",
			"INTERNAL_ERROR",
		])
		# Key should never appear in the result
		self.assertNotIn("test-probe-key", str(result))

	def test_test_deployment_exception_handling(self):
		"""test_deployment handles exceptions gracefully without raising."""
		frappe.set_user(self.admin_user)

		# Force the backend's evaluate() to raise mid-probe, the way a real transport/
		# provider exception would, and confirm it's caught rather than propagated,
		# and that the raw exception text (which may carry request/credential data,
		# per api.py's own docstring) never reaches the caller.
		from huf.ai.decision.backends.fake import FakeDecisionBackend

		def raising_evaluate(self, request):
			raise RuntimeError("boom: SECRET_KEY=test-probe-key leaked in a raw provider error")

		with mock.patch.object(FakeDecisionBackend, "evaluate", raising_evaluate):
			# Even if something goes wrong internally, test_deployment should return
			# a result, not raise
			result = api.test_deployment(self.deployment.name)

		# Should always return a dict with these keys
		self.assertEqual(result["status"], "failed")
		self.assertIn(result["error_code"], [None, "DEPLOYMENT_UNAVAILABLE", "INTERNAL_ERROR", "DECISION_FAILED"])
		# Exception details should never leak
		self.assertNotIn("SECRET_KEY", str(result))
