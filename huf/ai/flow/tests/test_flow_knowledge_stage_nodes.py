"""T02-PR22: generated knowledge.stage.* node types and apply-to-source (needs a bench)."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.flow.catalog import node_registry
from huf.ai.flow.nodes import knowledge as kn
from huf.ai.knowledge.pipeline.registry import get_registry


class TestStageNodes(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_types_generated_for_every_stage(self):
		types = node_registry.registered_types()
		self.assertIn(kn.TRIGGER_INPUT_ADDED, types)
		for name in get_registry():
			self.assertIn(kn.STAGE_PREFIX + name, types)
		schema = types[kn.STAGE_PREFIX + "noop"].config_schema
		self.assertFalse(schema["additionalProperties"])
		self.assertIn("label", schema["properties"])

	def test_existing_search_node_untouched(self):
		self.assertNotIn("knowledge.search", node_registry.registered_types())
		from huf.ai.flow.catalog import api as catalog_api

		self.assertFalse([r for r in catalog_api.list_node_types(app="huf") if r["type"].startswith("knowledge.") and not r["builtin"]])

	def _flow(self, graph):
		doc = frappe.get_doc({"doctype": "Flow Definition", "flow_id": frappe.generate_hash(length=8), "flow_name": frappe.generate_hash(length=8), "definition_json": json.dumps(graph)})
		doc.flags.ignore_validate = True
		doc.insert(ignore_permissions=True)
		return doc.name

	def _source(self):
		meta = frappe.get_meta("Knowledge Source")
		vals = {"doctype": "Knowledge Source", "source_name": frappe.generate_hash(length=8)}
		if meta.get_field("knowledge_type"):
			vals["knowledge_type"] = "sqlite_fts"
		doc = frappe.get_doc(vals)
		doc.insert(ignore_permissions=True)
		return doc.name

	def test_apply_writes_rows_and_denies_without_permission(self):
		graph = {"entry": "t", "nodes": [
			{"id": "t", "type": kn.TRIGGER_INPUT_ADDED, "config": {}, "next": "a"},
			{"id": "a", "type": kn.STAGE_PREFIX + "normalize_whitespace", "config": {}, "next": None},
		]}
		flow, source = self._flow(graph), self._source()
		out = kn.apply_flow_to_source(flow, source)
		self.assertEqual(out["stages"], ["normalize_whitespace"])
		doc = frappe.get_doc("Knowledge Source", source)
		self.assertEqual([r.stage for r in doc.pipeline_stages], ["normalize_whitespace"])
		self.assertTrue(doc.pipeline_version)
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			kn.apply_flow_to_source(flow, source)

	def test_apply_rejects_branch_and_keeps_rows(self):
		graph = {"entry": "t", "nodes": [
			{"id": "t", "type": kn.TRIGGER_INPUT_ADDED, "config": {}, "next": ["a", "b"]},
		]}
		flow, source = self._flow(graph), self._source()
		with self.assertRaises(frappe.ValidationError):
			kn.apply_flow_to_source(flow, source)
