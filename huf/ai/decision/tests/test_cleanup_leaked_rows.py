"""The dev-site cleanup finds the fixture names tests really leave behind, and rows that depend on them."""

from __future__ import annotations

import uuid

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision.tests import cleanup_leaked_rows as cleanup


class TestCleanupPlan(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.addClassCleanup(frappe.db.rollback)

	def _provider(self, name):
		return frappe.get_doc({
			"doctype": "AI Provider", "provider_name": name, "provider_brand": "other",
			"api_base_url": "https://example.test", "api_key": "k",
		}).insert(ignore_permissions=True)

	def test_leaked_names_from_real_runs_match(self):
		suffix = uuid.uuid4().hex[:8]
		provider = self._provider(f"TestApiProvider{suffix}")
		plan = cleanup.plan()
		self.assertIn(provider.name, plan["AI Provider"])

	def test_rows_depending_on_debris_are_found_by_structure(self):
		suffix = uuid.uuid4().hex[:8]
		provider = self._provider(f"TestApiProvider{suffix}")
		model = frappe.get_doc({
			"doctype": "AI Model", "model_name": f"odd-name-{suffix}", "provider": provider.name,
			"modalities": "Decision",
		}).insert(ignore_permissions=True)
		self.assertIn(model.name, cleanup.plan()["AI Model"])

	def test_rows_inserted_during_a_test_run_are_tagged(self):
		suffix = uuid.uuid4().hex[:8]
		provider = self._provider(f"Plainname{suffix}")
		self.assertIn(provider.name, cleanup._tagged(cleanup.TEST_TAG).get("AI Provider", set()))
		self.assertIn(provider.name, cleanup.plan()["AI Provider"])

	def test_seed_rows_need_include_seeds(self):
		suffix = uuid.uuid4().hex[:8]
		provider = self._provider(f"reqa{suffix}")
		frappe.db.delete("Tag Link", {"document_type": "AI Provider", "document_name": provider.name})
		self.assertNotIn(provider.name, cleanup.plan(0).get("AI Provider", set()))
		self.assertIn(provider.name, cleanup.plan(1)["AI Provider"])
