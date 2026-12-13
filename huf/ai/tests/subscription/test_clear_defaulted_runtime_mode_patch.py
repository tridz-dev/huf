# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt

"""Tests for the clear_defaulted_conversation_runtime_mode data patch."""

import frappe
from frappe.tests import IntegrationTestCase

from huf.patches.v1.clear_defaulted_conversation_runtime_mode import execute

PASSTHROUGH = "subscription_passthrough"


class TestClearDefaultedRuntimeModePatch(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self._docs = []
		self.addCleanup(self._cleanup)

	def _cleanup(self):
		frappe.db.rollback()
		for doctype, name in reversed(self._docs):
			try:
				frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
			except Exception:
				pass
		frappe.db.commit()

	def _provider(self, mode):
		doc = frappe.get_doc(
			{
				"doctype": "AI Provider",
				"provider_name": f"rtmode-{frappe.generate_hash(length=8)}",
				"provider_brand": "openai",
				"api_key": "test-key-12345",
			}
		).insert(ignore_permissions=True)
		self._docs.append(("AI Provider", doc.name))
		frappe.db.set_value("AI Provider", doc.name, "provider_mode", mode)
		return doc.name

	def _agent(self, provider):
		doc = frappe.get_doc(
			{
				"doctype": "Agent",
				"agent_name": f"rtmode-{frappe.generate_hash(length=8)}",
				"provider": provider,
				"instructions": "test",
			}
		)
		doc.flags.ignore_validate = True
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		self._docs.append(("Agent", doc.name))
		return doc.name

	def _conversation(self, agent=None, bound=False):
		doc = frappe.get_doc({"doctype": "Agent Conversation", "agent": agent})
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_validate = True
		doc.insert(ignore_permissions=True)
		self._docs.append(("Agent Conversation", doc.name))
		frappe.db.set_value("Agent Conversation", doc.name, "runtime_mode", PASSTHROUGH)
		if bound:
			frappe.db.set_value(
				"Agent Conversation",
				doc.name,
				{"subscription_runtime": "rt-x", "subscription_provider_session_id": "sess-1"},
			)
		return doc.name

	def _mode(self, name):
		return frappe.db.get_value("Agent Conversation", name, "runtime_mode")

	def test_clears_only_wrongly_defaulted(self):
		api_conv = self._conversation(self._agent(self._provider("API")))
		sub_conv = self._conversation(self._agent(self._provider("Subscription CLI")))
		orphan_conv = self._conversation(None)
		bound_conv = self._conversation(self._agent(self._provider("API")), bound=True)
		local_conv = self._conversation(self._agent(self._provider("Local Endpoint")))
		blank_conv = self._conversation(self._agent(None))

		execute()

		self.assertFalse(self._mode(api_conv))
		self.assertFalse(self._mode(local_conv))
		self.assertFalse(self._mode(blank_conv))
		self.assertEqual(self._mode(sub_conv), PASSTHROUGH)
		self.assertEqual(self._mode(orphan_conv), PASSTHROUGH)
		self.assertEqual(self._mode(bound_conv), PASSTHROUGH)

		before = frappe.db.get_value("Agent Conversation", api_conv, "modified")
		execute()
		self.assertFalse(self._mode(api_conv))
		self.assertEqual(self._mode(sub_conv), PASSTHROUGH)
		self.assertEqual(self._mode(orphan_conv), PASSTHROUGH)
		self.assertEqual(self._mode(bound_conv), PASSTHROUGH)
		self.assertEqual(frappe.db.get_value("Agent Conversation", api_conv, "modified"), before)
