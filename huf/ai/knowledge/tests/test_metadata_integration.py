"""Bench tests: metadata schema DocTypes, input validation, bulk manifests, describe API, tool."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge.api import metadata as api
from huf.ai.knowledge.bulk_api import _validate_entry, create_ingestion_header
from huf.ai.knowledge.bulk_materialize import materialize
from huf.ai.knowledge.indexer import _build_chunk_data, _input_metadata
from huf.ai.knowledge.pipeline.base import PipelineChunk, PipelineDoc
from huf.ai.knowledge.tool import (
	handle_get_knowledge_sources,
	handle_knowledge_search,
)

SRC = "T02PR12 Meta Source"
PLAIN = "T02PR12 Plain Source"
FIELDS = [
	{"fieldname": "year", "type": "number"},
	{"fieldname": "dept", "type": "enum", "allowed_values": "hr\nit"},
	{"fieldname": "author", "type": "string"},
]


def _make_source(name, **extra):
	if frappe.db.exists("Knowledge Source", name):
		frappe.delete_doc("Knowledge Source", name, force=True)
	return frappe.get_doc(
		{
			"doctype": "Knowledge Source",
			"source_name": name,
			"scope": "Global",
			"knowledge_type": "sqlite_fts",
			"status": "Ready",
			"chunk_size": 512,
			"chunk_overlap": 50,
			**extra,
		}
	).insert(ignore_permissions=True)


def _make_input(source, **extra):
	return frappe.get_doc(
		{"doctype": "Knowledge Input", "knowledge_source": source, "input_type": "Text",
		 "text": extra.pop("text", "hello metadata world"), **extra}
	).insert(ignore_permissions=True)


class TestMetadataIntegration(IntegrationTestCase):
	def _purge(self):
		# materialize() commits, so rollback alone cannot clean up after it.
		frappe.db.rollback()
		for n in (SRC, PLAIN, "T02PR12 Bad"):
			frappe.db.delete("Knowledge Input", {"knowledge_source": n})
			frappe.db.delete("Knowledge Ingestion", {"knowledge_source": n})
			frappe.db.delete("Knowledge Metadata Field", {"parent": n})
			frappe.db.delete("Knowledge Source", {"name": n})
		frappe.db.commit()

	def setUp(self):
		frappe.set_user("Administrator")
		self._purge()
		self.source = _make_source(SRC, metadata_fields=FIELDS, enforce_schema=1)
		self.plain = _make_source(PLAIN)

	def tearDown(self):
		frappe.set_user("Administrator")
		self._purge()

	# --- schema on the source -------------------------------------------
	def test_schema_normalized_on_save(self):
		doc = frappe.get_doc("Knowledge Source", SRC)
		rows = {r.fieldname: r for r in doc.metadata_fields}
		self.assertIn("gte", rows["year"].operators)
		self.assertEqual(rows["dept"].allowed_values, "hr\nit")

	def test_invalid_schema_rejected(self):
		for bad in (
			[{"fieldname": "input_id", "type": "string"}],
			[{"fieldname": "d", "type": "enum"}],
			[{"fieldname": "a"}, {"fieldname": "a"}],
		):
			with self.assertRaises(frappe.ValidationError):
				_make_source("T02PR12 Bad", metadata_fields=bad)
		frappe.db.rollback()

	def test_no_schema_means_empty(self):
		self.assertEqual(api.get_schema(PLAIN), ([], False))

	# --- input validation -----------------------------------------------
	def test_input_metadata_coerced_and_stored(self):
		doc = _make_input(SRC, metadata_json=json.dumps({"year": "2024", "dept": "hr"}))
		self.assertEqual(json.loads(doc.metadata_json), {"dept": "hr", "year": 2024})

	def test_input_reserved_key_rejected_even_without_schema(self):
		with self.assertRaises(frappe.ValidationError):
			_make_input(PLAIN, metadata_json=json.dumps({"input_id": "x"}))

	def test_input_enforced_schema_rejects_unknown_and_bad_enum(self):
		with self.assertRaises(frappe.ValidationError):
			_make_input(SRC, metadata_json=json.dumps({"nope": 1}))
		with self.assertRaises(frappe.ValidationError):
			_make_input(SRC, metadata_json=json.dumps({"dept": "legal"}))

	def test_input_free_form_when_not_enforced(self):
		doc = frappe.get_doc("Knowledge Source", SRC)
		doc.enforce_schema = 0
		doc.save()
		_make_input(SRC, metadata_json=json.dumps({"anything": "ok"}), text="other text")

	def test_input_without_metadata_still_valid(self):
		_make_input(SRC, text="no meta")

	# --- chunk propagation ----------------------------------------------
	def test_chunk_metadata_merged_and_reserved_stripped(self):
		doc = _make_input(SRC, metadata_json=json.dumps({"year": 2024}))
		pdoc = PipelineDoc(text="abc", metadata={"author": "extracted"})
		pdoc.chunks.append(PipelineChunk("abc", 0, 0, 3))
		meta = _build_chunk_data(doc, pdoc)[0]["metadata"]
		self.assertEqual(meta["year"], 2024)
		self.assertEqual(meta["author"], "extracted")
		fake = frappe._dict(metadata_json=json.dumps({"input_id": "evil", "year": 1}))
		self.assertEqual(_input_metadata(fake), {"year": 1})
		self.assertEqual(_input_metadata(frappe._dict(metadata_json="{bad")), {})

	# --- bulk -------------------------------------------------------------
	def test_bulk_entry_validation(self):
		schema, enforce = api.get_schema(SRC)
		entry, err = _validate_entry(
			{"file": "f", "external_key": "k", "metadata": {"year": "2020"}}, schema, enforce
		)
		self.assertIsNone(err)
		self.assertEqual(entry["metadata"], {"year": 2020})
		for bad in ({"year": "x"}, {"input_id": "x"}, {"unknown": 1}):
			entry, err = _validate_entry({"file": "f", "external_key": "k", "metadata": bad}, schema, enforce)
			self.assertIsNone(entry)
			self.assertIn("Invalid metadata", str(err))
		entry, err = _validate_entry({"file": "f", "external_key": "k"}, schema, enforce)
		self.assertIsNone(entry["metadata"])

	def _file(self, name, content):
		return frappe.get_doc(
			{"doctype": "File", "file_name": name, "content": content, "is_private": 1}
		).insert(ignore_permissions=True)

	def test_bulk_materialize_carries_metadata_and_reindexes_on_change(self):
		f = self._file("t02pr12-a.txt", b"alpha content for metadata")
		entry = {"external_key": "a", "file": f.name, "file_url": f.file_url,
			"checksum": "a" * 64, "metadata": {"year": 2024, "dept": "it"}}
		ing = create_ingestion_header(SRC, [entry])
		materialize(ing.name, [entry])
		row = frappe.get_doc("Knowledge Input", {"knowledge_source": SRC, "external_key": "a"})
		self.assertEqual(json.loads(row.metadata_json), {"dept": "it", "year": 2024})
		# Unchanged file + unchanged metadata => skipped.
		frappe.db.set_value("Knowledge Input", row.name, "status", "Indexed")
		frappe.db.set_value("Knowledge Ingestion", ing.name, "status", "Completed")
		ing2 = create_ingestion_header(SRC, [entry])
		stats = materialize(ing2.name, [entry])
		self.assertEqual(stats["skipped_unchanged"], 1)
		# Same file, new metadata => re-queued.
		frappe.db.set_value("Knowledge Input", row.name, "status", "Indexed")
		frappe.db.set_value("Knowledge Ingestion", ing2.name, "status", "Completed")
		entry2 = {**entry, "metadata": {"year": 2025}}
		ing3 = create_ingestion_header(SRC, [entry2])
		stats = materialize(ing3.name, [entry2])
		self.assertEqual(stats["reused"], 1)
		row.reload()
		self.assertEqual(row.status, "Pending")
		self.assertEqual(json.loads(row.metadata_json), {"year": 2025})

	# --- describe API ----------------------------------------------------
	def test_describe_schema(self):
		_make_input(SRC, metadata_json=json.dumps({"author": "ann"}))
		out = api.describe_schema(SRC)
		self.assertTrue(out["enforce_schema"])
		self.assertEqual([f["fieldname"] for f in out["fields"]], ["year", "dept", "author"])
		self.assertEqual(out["sample_values"], {"author": ["ann"]})
		self.assertEqual(api.describe_schema(PLAIN)["fields"], [])

	def test_describe_missing_source(self):
		with self.assertRaises(frappe.DoesNotExistError):
			api.describe_schema("T02PR12 nope")

	def test_permission_denied(self):
		user = "t02pr12-guest@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "g",
				"send_welcome_email": 0, "roles": [{"role": "Guest"}]}).insert(ignore_permissions=True)
		frappe.set_user(user)
		with self.assertRaises(frappe.PermissionError):
			api.describe_schema(SRC)
		with self.assertRaises(frappe.PermissionError):
			api.save_schema(SRC, [{"fieldname": "x"}], 0)
		frappe.set_user("Administrator")
		self.assertEqual([f["fieldname"] for f in api.get_schema(SRC)[0]][:1], ["year"])

	def test_save_schema_roundtrip(self):
		out = api.save_schema(PLAIN, json.dumps([{"fieldname": "region", "type": "string"}]), 1)
		self.assertTrue(out["enforce_schema"])
		self.assertEqual(out["fields"][0]["fieldname"], "region")
		with self.assertRaises(frappe.ValidationError):
			api.save_schema(PLAIN, [{"fieldname": "page"}], 0)

	# --- agent tool -------------------------------------------------------
	def _agent(self, source):
		name = "T02PR12 Agent"
		if frappe.db.exists("Agent", name):
			frappe.delete_doc("Agent", name, force=True)
		if not frappe.db.exists("AI Provider", "TestProvider"):
			frappe.get_doc({"doctype": "AI Provider", "provider_name": "TestProvider",
				"provider_brand": "openai", "api_key": "dummy"}).insert(ignore_permissions=True)
		if not frappe.db.exists("AI Model", "gpt-4"):
			frappe.get_doc({"doctype": "AI Model", "model_name": "gpt-4",
				"provider": "TestProvider"}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "Agent", "agent_name": name, "provider": "TestProvider",
			"model": "gpt-4", "instructions": "x",
			"agent_knowledge": [{"knowledge_source": source, "mode": "Optional", "priority": 1}],
		}).insert(ignore_permissions=True)
		return name

	def test_get_knowledge_sources_lists_fields(self):
		agent = self._agent(SRC)
		text = handle_get_knowledge_sources(agent)
		self.assertIn("year (number)", text)
		self.assertIn("Values: hr, it", text)
		plain_agent = self._agent(PLAIN)
		self.assertNotIn("Filterable metadata fields", handle_get_knowledge_sources(plain_agent))

	def test_search_validates_filters_against_enforced_schema(self):
		agent = self._agent(SRC)
		with patch("huf.ai.knowledge.tool._knowledge_search", return_value=[]) as search:
			for bad in ({"nope": 1}, {"field": "dept", "op": "gt", "value": "hr"},
				{"field": "year", "op": "gte", "value": "abc"}):
				out = handle_knowledge_search(agent, "q", filters=bad)
				self.assertIn("does not match the metadata schema", out)
			search.assert_not_called()
			handle_knowledge_search(agent, "q", filters={"field": "year", "op": "gte", "value": 2024})
			search.assert_called_once()

	def test_search_free_form_without_enforcement(self):
		agent = self._agent(PLAIN)
		with patch("huf.ai.knowledge.tool._knowledge_search", return_value=[]) as search:
			handle_knowledge_search(agent, "q", filters={"anything": 1})
			search.assert_called_once()
		frappe.db.set_value("Knowledge Source", SRC, "enforce_schema", 0)
		agent = self._agent(SRC)
		with patch("huf.ai.knowledge.tool._knowledge_search", return_value=[]) as search:
			out = handle_knowledge_search(agent, "q", filters={"unknown": 1})
			search.assert_called_once()
			self.assertNotIn("metadata schema", out)

	# --- per-document editing ---------------------------------------------
	def test_set_input_metadata(self):
		doc = _make_input(SRC)
		out = api.set_input_metadata(doc.name, json.dumps({"year": "2022"}))
		self.assertEqual(out["metadata"], {"year": 2022})
		with self.assertRaises(frappe.ValidationError):
			api.set_input_metadata(doc.name, json.dumps({"input_type": "x"}))
		with self.assertRaises(frappe.DoesNotExistError):
			api.set_input_metadata("nope-nope", "{}")
		user = "t02pr12-guest2@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": "g",
				"send_welcome_email": 0, "roles": [{"role": "Guest"}]}).insert(ignore_permissions=True)
		frappe.set_user(user)
		with self.assertRaises(frappe.PermissionError):
			api.set_input_metadata(doc.name, "{}")
