"""Real-DB checks: the whitelisted knowledge_search cannot forge log rows or skip permissions."""

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import retriever

USER = "rag-sec-test@example.com"


class TestKnowledgeSearchEndpoint(IntegrationTestCase):
	def setUp(self):
		if not frappe.db.exists("User", USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": USER,
					"first_name": "Sec",
					"send_welcome_email": 0,
					"roles": [{"role": "Guest"}],
				}
			).insert(ignore_permissions=True)
		# Keyword sources need no embedding provider, so the search (and its log row) works on any site.
		self.source = frappe.db.get_value(
			"Knowledge Source", {"status": "Ready", "knowledge_type": "sqlite_fts"}, "name"
		)
		frappe.set_user(USER)

	def tearDown(self):
		frappe.set_user("Administrator")

	def _count(self, **filters):
		return frappe.db.count("Knowledge Retrieval Log", filters)

	def test_client_cannot_skip_permission(self):
		if not self.source:
			self.skipTest("no Ready Knowledge Source on this site")
		with self.assertRaises(frappe.PermissionError):
			retriever.knowledge_search("tax", knowledge_source=self.source)

	def test_json_string_sources_from_http_are_parsed_not_split(self):
		# Over HTTP, lists arrive as JSON strings; they must not be iterated character by character.
		import json
		from unittest.mock import patch

		with (
			patch.object(retriever, "_knowledge_search", return_value=[]) as inner,
			patch.object(frappe, "has_permission", return_value=True) as perm,
		):
			retriever.knowledge_search("tax", knowledge_sources=json.dumps(["Alpha", "Beta"]))
		self.assertEqual([c.args[2] for c in perm.call_args_list], ["Alpha", "Beta"])
		self.assertEqual(
			inner.call_args.kwargs.get("knowledge_sources", inner.call_args.args[2:3]), ["Alpha", "Beta"]
		)

	def test_forged_agent_and_flags_are_ignored_over_http_dispatch(self):
		# frappe drops request args that are not in the function signature, so these never reach the code
		import inspect

		allowed = set(inspect.signature(retriever.knowledge_search).parameters)
		self.assertFalse({"agent", "log", "ignore_permissions"} & allowed)
		self.assertEqual(
			frappe.get_attr("huf.ai.knowledge.retriever.knowledge_search"), retriever.knowledge_search
		)

	def test_internal_search_still_logs_agent_for_trusted_callers(self):
		frappe.set_user("Administrator")
		if not self.source:
			self.skipTest("no Ready Knowledge Source on this site")
		before = self._count(agent="Trusted Bot")
		retriever._knowledge_search(
			"tax", knowledge_source=self.source, agent="Trusted Bot", ignore_permissions=True
		)
		self.assertEqual(self._count(agent="Trusted Bot"), before + 1)
		frappe.db.rollback()
