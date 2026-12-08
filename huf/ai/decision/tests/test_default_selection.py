"""Default semantics for decision models and deployments.

Scope of "default" is one Decision Model: exactly one of its deployments is the default
(flagged, enabled, not failing). The model list puts usable models first so a picker that
preselects the first row never lands on a disabled or deployment-less model.

Rows are inserted without committing, so the class rollback removes them.
"""

from __future__ import annotations

import unittest
import uuid

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision import api
from huf.ai.decision.api.defaults import (
	is_usable_deployment,
	is_usable_model,
	resolve_default_deployment,
)


def dep(name, **kw):
	return {"name": name, "enabled": 1, "health_status": "", "is_default_for_model": 0, "priority": 0, **kw}


class TestDefaultResolutionPure(unittest.TestCase):
	def test_disabled_or_failing_flag_is_never_the_default(self):
		deps = [dep("a", is_default_for_model=1, enabled=0), dep("b", is_default_for_model=1, health_status="failed")]
		self.assertIsNone(resolve_default_deployment(deps))

	def test_legacy_duplicates_resolve_to_one(self):
		deps = [
			dep("late", is_default_for_model=1, priority=5),
			dep("early", is_default_for_model=1, priority=1),
			dep("tie-b", is_default_for_model=1, priority=1),
		]
		self.assertEqual(resolve_default_deployment(deps), "early")

	def test_no_flag_means_no_default(self):
		self.assertIsNone(resolve_default_deployment([dep("a"), dep("b")]))

	def test_model_usability(self):
		self.assertFalse(is_usable_model({"enabled": 0, "deployments": [dep("a")]}))
		self.assertFalse(is_usable_model({"enabled": 1, "deployments": [dep("a", enabled=0)]}))
		self.assertFalse(is_usable_model({"enabled": 1, "deployments": []}))
		self.assertTrue(is_usable_model({"enabled": 1, "deployments": [dep("a", health_status="ok")]}))
		self.assertFalse(is_usable_deployment(dep("a", health_status="timeout")))


class TestDefaultSelectionOnSite(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.addClassCleanup(frappe.db.rollback)
		cls.suffix = uuid.uuid4().hex[:8]
		cls.provider = frappe.get_doc({
			"doctype": "AI Provider",
			"provider_name": f"TestDefaultsProvider{cls.suffix}",
			"provider_brand": "other",
			"api_base_url": "https://example.test",
			"api_key": "test-secret-key",
		}).insert(ignore_permissions=True)
		cls.ai_model = frappe.get_doc({
			"doctype": "AI Model",
			"model_name": f"test-defaults-{cls.suffix}",
			"provider": cls.provider.name,
			"modalities": "Decision",
		}).insert(ignore_permissions=True)
		cls.model_class = frappe.get_doc({
			"doctype": "Decision Model Class",
			"class_key": f"test_defaults_class_{cls.suffix}",
			"class_name": "Test Defaults Class",
			"enabled": 1,
		}).insert(ignore_permissions=True)
		cls.family = frappe.get_doc({
			"doctype": "Decision Model Family",
			"family_key": f"test_defaults_family_{cls.suffix}",
			"family_name": "Test Defaults Family",
			"adapter_id": "fake",
			"model_class": cls.model_class.name,
			"enabled": 1,
		}).insert(ignore_permissions=True)

	def _model(self, tag, enabled=1):
		return frappe.get_doc({
			"doctype": "Decision Model",
			"model_key": f"test-defaults-{tag}-{self.suffix}",
			"model_name": f"Test Defaults {tag} {self.suffix}",
			"family": self.family.name,
			"canonical_version": "1.0",
			"enabled": enabled,
		}).insert(ignore_permissions=True)

	def _deployment(self, model, tag, **kw):
		return frappe.get_doc({
			"doctype": "Decision Deployment",
			"deployment_key": f"dep-defaults-{tag}-{self.suffix}",
			"deployment_name": f"Test Defaults Deployment {tag}",
			"decision_model": model.name,
			"ai_model": self.ai_model.name,
			"provider": self.provider.name,
			"provider_model_id": self.ai_model.name,
			"wire_protocol": "systemone",
			"priority": 100,
			"enabled": 1,
			**kw,
		}).insert(ignore_permissions=True)

	def test_second_default_for_one_model_is_rejected(self):
		model = self._model("dup")
		self._deployment(model, "dup1", is_default_for_model=1)
		with self.assertRaises(frappe.ValidationError):
			self._deployment(model, "dup2", is_default_for_model=1)

	def test_defaults_in_different_models_do_not_conflict(self):
		self._deployment(self._model("m1"), "iso1", is_default_for_model=1)
		self._deployment(self._model("m2"), "iso2", is_default_for_model=1)

	def test_set_default_moves_the_flag_and_keeps_one(self):
		model = self._model("move")
		first = self._deployment(model, "mv1", is_default_for_model=1)
		second = self._deployment(model, "mv2")
		result = api.set_default_deployment(second.name)
		self.assertEqual(result["cleared"], [first.name])
		flagged = frappe.get_all(
			"Decision Deployment", filters={"decision_model": model.name, "is_default_for_model": 1}, pluck="name"
		)
		self.assertEqual(flagged, [second.name])

	def test_set_default_refuses_a_disabled_deployment(self):
		model = self._model("off")
		off = self._deployment(model, "off1", enabled=0)
		with self.assertRaises(frappe.ValidationError):
			api.set_default_deployment(off.name)

	def test_model_list_is_usable_first_with_resolved_default(self):
		disabled = self._model("lst-off", enabled=0)
		self._deployment(disabled, "lst-off", is_default_for_model=1)
		bare = self._model("lst-bare")
		good = self._model("lst-good")
		self._deployment(good, "lst-good", is_default_for_model=1)
		rows = api.list_decision_models()
		names = [r["name"] for r in rows]
		for unusable in (disabled.name, bare.name):
			self.assertGreater(names.index(unusable), names.index(good.name))
		first_unusable = next(i for i, r in enumerate(rows) if not r["usable"])
		self.assertTrue(all(r["usable"] for r in rows[:first_unusable]))
		self.assertTrue(all(not r["usable"] for r in rows[first_unusable:]))
		row = next(r for r in rows if r["name"] == good.name)
		self.assertEqual(row["default_deployment"], row["deployments"][0]["name"])
		self.assertTrue(row["deployments"][0]["is_default_for_model"])
		self.assertIsNone(next(r for r in rows if r["name"] == disabled.name)["default_deployment"])
