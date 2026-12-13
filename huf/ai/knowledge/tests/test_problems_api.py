"""Library search escaping, counted-by-name queries and the Problems center (needs a bench DB)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge.api import library, problems


def _source(name: str, status: str = "Ready") -> str:
	doc = frappe.get_doc(
		{"doctype": "Knowledge Source", "source_name": name, "knowledge_type": "sqlite_fts", "scope": "Site"}
	).insert(ignore_permissions=True)
	frappe.db.set_value("Knowledge Source", doc.name, "status", status)
	return doc.name


def _input(source: str, status: str, error: str | None = None, title: str = "doc") -> str:
	doc = frappe.get_doc(
		{
			"doctype": "Knowledge Input",
			"knowledge_source": source,
			"input_type": "Text",
			"title": title,
			"text": "x",
		}
	)
	doc.flags.ignore_validate = True
	doc.insert(ignore_permissions=True)
	frappe.db.set_value("Knowledge Input", doc.name, {"status": status, "error_message": error})
	return doc.name


class TestLibraryAndProblems(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def tearDown(self):
		frappe.db.rollback()

	def test_search_treats_percent_and_underscore_literally(self):
		a = _source("Q4 100% plan")
		_source("Q4 1000 plan")
		_source("under_score")
		_source("underXscore")
		self.assertEqual([r["name"] for r in library.get_library(search="100%")["items"]], [a])
		self.assertEqual(len(library.get_library(search="under_score")["items"]), 1)

	def test_counts_only_for_matching_sources(self):
		a = _source("alpha-lib")
		b = _source("beta-lib")
		_input(a, "Indexed")
		_input(a, "Error", "401 Unauthorized")
		_input(b, "Indexed")
		res = library.get_library(search="alpha-lib")
		self.assertEqual(res["total"], 1)
		self.assertEqual(res["items"][0]["counts"], {"total": 2, "indexed": 1, "pending": 0, "failed": 1, "skipped": 0})
		self.assertEqual(res["items"][0]["health"], "attention")
		self.assertIn("description", res["items"][0])

	def test_problems_group_by_cause(self):
		s = _source("probs-a")
		bad = _source("probs-broken", status="Error")
		frappe.db.set_value("Knowledge Source", bad, "error_message", "Pinecone 401 Unauthorized")
		_input(s, "Error", "password protected", "x.pdf")
		_input(s, "Error", "password protected", "y.pdf")
		_input(s, "Error", "weird traceback", "z.pdf")
		res = problems.get_problems()
		kinds = {g["id"]: g for g in res["groups"]}
		pw = kinds["failed:This file is protected with a password."]
		self.assertEqual(sum(1 for r in pw["rows"] if r["source"] == s), 2)
		mine = sum(1 for g in res["groups"] if g["kind"] == "failed" for r in g["rows"] if r["source"] == s)
		self.assertEqual(mine, 3)
		self.assertTrue(
			any(r["source"] == bad for g in res["groups"] if g["kind"] == "source" for r in g["rows"])
		)
		self.assertEqual(problems.get_problem_count(), res["totals"]["problems"])

	def test_stalled_detected_and_preview_trimmed(self):
		s = _source("probs-stall")
		ids = [_input(s, "Pending", title=f"d{i}") for i in range(7)]
		frappe.db.sql(
			"update `tabKnowledge Input` set modified = '2020-01-01 00:00:00' where name in %s", (ids,)
		)
		g = next(g for g in problems.get_problems()["groups"] if g["kind"] == "stalled")
		self.assertGreaterEqual(g["count"], 7)
		self.assertEqual(len(g["rows"]), problems.PREVIEW_ROWS)
		full = next(g for g in problems.get_problems(expand="stalled")["groups"] if g["kind"] == "stalled")
		self.assertTrue({i for i in ids} <= {r["id"] for r in full["rows"]})

	def test_retry_requeues_failed_only(self):
		s = _source("probs-retry")
		bad = _input(s, "Error", "timeout")
		ok = _input(s, "Indexed")
		with patch.object(frappe, "enqueue") as enq, patch.object(frappe.db, "commit"):
			res = problems.retry_problems(knowledge_source=s)
		self.assertGreaterEqual(res["retried"], 1)
		self.assertEqual(frappe.db.get_value("Knowledge Input", bad, "status"), "Pending")
		self.assertEqual(frappe.db.get_value("Knowledge Input", ok, "status"), "Indexed")
		self.assertTrue(enq.called)

	def test_retry_needs_a_scope_or_confirmation(self):
		with self.assertRaises(frappe.ValidationError):
			problems.retry_problems()

	def test_retry_denied_without_permission(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			problems.retry_problems()


class TestConnectionProbe(IntegrationTestCase):
	def test_keyword_backend_connects(self):
		from huf.ai.knowledge.api.connection import test_connection

		res = test_connection({"knowledge_type": "sqlite_fts"})
		self.assertTrue(res["ok"], res)

	def test_unreachable_database_gives_plain_message(self):
		from huf.ai.knowledge.api.connection import test_connection

		res = test_connection(
			{
				"knowledge_type": "pgvector",
				"pgvector_connection_mode": "External PostgreSQL",
				"pgvector_host": "127.0.0.1",
				"pgvector_port": 1,
				"pgvector_database": "x",
				"pgvector_user": "x",
				"embedding_model": "openai/text-embedding-3-small",
				"vector_dimension": 1536,
			}
		)
		self.assertFalse(res["ok"])
		self.assertNotIn("Traceback", res["message"])
		self.assertTrue(res["message"])

	def test_requires_type_and_permission(self):
		from huf.ai.knowledge.api.connection import test_connection

		with self.assertRaises(frappe.ValidationError):
			test_connection({})
		frappe.set_user("Guest")
		try:
			with self.assertRaises(frappe.PermissionError):
				test_connection({"knowledge_type": "sqlite_fts"})
		finally:
			frappe.set_user("Administrator")


class TestEmbeddingOptions(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_only_providers_that_are_set_up(self):
		from huf.ai.knowledge.api.embedding_models import get_embedding_options

		prov = frappe.get_all("AI Provider", pluck="name", limit=2)
		if len(prov) < 2:
			self.skipTest("needs two AI Provider rows")
		keyed, bare = prov
		from frappe.utils.password import set_encrypted_password

		set_encrypted_password("AI Provider", keyed, "unit-test-key", "api_key")
		frappe.db.set_value("AI Provider", bare, "is_local_llm", 0)
		frappe.db.delete("__Auth", {"doctype": "AI Provider", "name": bare, "fieldname": "api_key"})
		res = get_embedding_options()
		names = {p["name"] for p in res["providers"]}
		self.assertIn(keyed, names)
		self.assertNotIn(bare, names)
		self.assertTrue(all(m["provider"] in names for m in res["models"]))


class TestConnectionMessages(IntegrationTestCase):
	def test_authored_validation_message_is_shown_and_not_queued(self):
		from huf.ai.knowledge.api.connection import test_connection

		res = test_connection({"knowledge_type": "pinecone", "embedding_model": "x", "vector_dimension": 8})
		self.assertFalse(res["ok"])
		self.assertIn("API key", res["message"])
		self.assertEqual(frappe.local.message_log, [])
