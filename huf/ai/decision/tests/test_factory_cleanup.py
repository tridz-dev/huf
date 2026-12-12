"""Factory rows are removed by ``cleanup_fixtures`` and Frappe's ``_Test*`` records are found as debris."""

from __future__ import annotations

import uuid

import frappe
from frappe.tests.utils import FrappeTestCase

from huf.ai.decision.tests import cleanup_leaked_rows as cleanup
from huf.testing import factories, fixture_registry


class TestFactoryCleanup(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")

	def test_committed_factory_rows_are_deleted_by_cleanup(self):
		provider = factories.make_ai_provider()
		agent = factories.make_agent(provider=provider.name, model=factories.make_ai_model(provider=provider.name).name)
		frappe.db.commit()
		self.addCleanup(fixture_registry.cleanup_fixtures)

		fixture_registry.cleanup_fixtures()

		self.assertFalse(frappe.db.exists("Agent", agent.name))
		self.assertFalse(frappe.db.exists("AI Provider", provider.name))

	def test_rows_already_removed_by_the_test_are_skipped(self):
		provider = factories.make_ai_provider()
		frappe.delete_doc("AI Provider", provider.name, force=True, ignore_permissions=True)
		fixture_registry.cleanup_fixtures()  # must not raise

	def test_frappe_test_records_are_planned_for_removal(self):
		suffix = uuid.uuid4().hex[:6]
		provider = frappe.get_doc({
			"doctype": "AI Provider", "provider_name": f"_TestProv{suffix}", "provider_brand": "other",
			"api_base_url": "https://example.test", "api_key": "k",
		}).insert(ignore_permissions=True)
		frappe.db.delete("Tag Link", {"document_type": "AI Provider", "document_name": provider.name})
		self.assertIn(provider.name, cleanup.plan()["AI Provider"])
