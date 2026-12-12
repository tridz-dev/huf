"""Bench tests: mandatory context path with inferred metadata filters (stubbed search and LLM)."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import context_builder as cb
from huf.testing.factories import ensure_non_decision_ai_model
from huf.ai.knowledge.retrieval.query_filters import InferredFilters

AGENT = "T02PR13 Filter Agent"
SOURCE = "T02PR13 Meta Filter Src"
CHUNK = {"chunk_id": "c1", "source": SOURCE, "text": "HR policy text", "title": "Policy", "metadata": {}}
SPEC = {"field": "dept", "op": "eq", "value": "hr"}


def _ensure_fixture():
	if not frappe.db.exists("Knowledge Source", SOURCE):
		frappe.get_doc(
			{
				"doctype": "Knowledge Source",
				"source_name": SOURCE,
				"scope": "Global",
				"knowledge_type": "sqlite_fts",
				"status": "Ready",
				"chunk_size": 512,
				"chunk_overlap": 50,
				"metadata_fields": [{"fieldname": "dept", "type": "enum", "allowed_values": "hr\nit"}],
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("Agent", AGENT):
		frappe.get_doc(
			{
				"doctype": "Agent",
				"agent_name": AGENT,
				"instructions": "Answer from the knowledge base.",
				"agent_modality": "Text",
				"provider": frappe.db.get_value("AI Provider", {}, "name"),
				"model": ensure_non_decision_ai_model(),
				"agent_knowledge": [{"knowledge_source": SOURCE, "mode": "Mandatory", "max_chunks": 3}],
			}
		).insert(ignore_permissions=True)


def _set_auto(enabled, fallback=1):
	frappe.db.set_value(
		"Agent Knowledge",
		{"parent": AGENT, "knowledge_source": SOURCE},
		{"auto_filter": enabled, "auto_filter_fallback": fallback},
	)


class TestMandatoryContextAutoFilter(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		_ensure_fixture()
		_set_auto(0)

	def test_default_off_never_infers_and_searches_unfiltered(self):
		with (
			patch.object(cb, "infer_filters") as infer,
			patch.object(cb, "knowledge_search", return_value=[CHUNK]) as search,
		):
			out = cb.build_knowledge_context(AGENT, "hr leave policy?")
		infer.assert_not_called()
		self.assertNotIn("filters", search.call_args.kwargs)
		self.assertNotIn("inferred_filters", out)
		self.assertEqual(out["sources_used"], [SOURCE])

	def test_enabled_passes_validated_filter_to_search(self):
		_set_auto(1)
		with (
			patch.object(cb, "infer_filters", return_value=InferredFilters(spec=SPEC, confidence=0.9)),
			patch.object(cb, "knowledge_search", return_value=[CHUNK]) as search,
		):
			out = cb.build_knowledge_context(AGENT, "what does HR say?")
		self.assertEqual(search.call_count, 1)
		self.assertEqual(search.call_args.kwargs["filters"], SPEC)
		self.assertEqual(out["inferred_filters"][0]["filters"], SPEC)
		self.assertFalse(out["inferred_filters"][0]["fallback_used"])

	def test_empty_filtered_result_falls_back_to_unfiltered(self):
		_set_auto(1, fallback=1)
		with (
			patch.object(cb, "infer_filters", return_value=InferredFilters(spec=SPEC, confidence=0.9)),
			patch.object(cb, "knowledge_search", side_effect=[[], [CHUNK]]) as search,
		):
			out = cb.build_knowledge_context(AGENT, "what does HR say?")
		self.assertEqual(search.call_count, 2)
		self.assertIsNone(search.call_args_list[1].kwargs.get("filters"))
		self.assertTrue(out["inferred_filters"][0]["fallback_used"])
		self.assertEqual(out["sources_used"], [SOURCE])

	def test_fallback_disabled_keeps_empty_result(self):
		_set_auto(1, fallback=0)
		with (
			patch.object(cb, "infer_filters", return_value=InferredFilters(spec=SPEC, confidence=0.9)),
			patch.object(cb, "knowledge_search", return_value=[]) as search,
		):
			out = cb.build_knowledge_context(AGENT, "what does HR say?")
		self.assertEqual(search.call_count, 1)
		self.assertEqual(out["sources_used"], [])

	def test_inference_failure_degrades_to_unfiltered(self):
		_set_auto(1)
		with (
			patch.object(cb, "infer_filters", side_effect=RuntimeError("llm down")),
			patch.object(cb, "knowledge_search", return_value=[CHUNK]) as search,
		):
			out = cb.build_knowledge_context(AGENT, "what does HR say?")
		self.assertNotIn("filters", search.call_args.kwargs)
		self.assertEqual(out["sources_used"], [SOURCE])

	def test_no_read_permission_skips_inference_and_search(self):
		_set_auto(1)
		with (
			patch.object(frappe, "has_permission", return_value=False),
			patch.object(cb, "infer_filters") as infer,
			patch.object(cb, "knowledge_search") as search,
		):
			out = cb.build_knowledge_context(AGENT, "what does HR say?")
		infer.assert_not_called()
		search.assert_not_called()
		self.assertEqual(out["sources_used"], [])

	def test_scope_is_passed_through_untouched(self):
		_set_auto(1)
		with (
			patch.object(cb, "infer_filters", return_value=InferredFilters(spec=SPEC, confidence=0.9)),
			patch.object(cb, "knowledge_search", return_value=[CHUNK]) as search,
		):
			cb.build_knowledge_context(AGENT, "what does HR say?")
		self.assertFalse(search.call_args.kwargs["ignore_permissions"])
		self.assertEqual(search.call_args.kwargs["agent"], AGENT)
