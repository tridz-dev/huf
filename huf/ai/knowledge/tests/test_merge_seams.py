"""Regression tests for the seams where knowledge engine v2 was merged onto the security-hardening and citations work.

Run: bench --site <site> run-tests --app huf --module huf.ai.knowledge.tests.test_merge_seams
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from huf.ai.knowledge import context_builder as cb

SPEC = {"field": "year", "op": "eq", "value": 2024}


def _chunk(source, text="t", **meta):
	return {"text": text, "title": "T", "score": 0.9, "chunk_id": f"{source}-1", "source": source, "metadata": meta}


class _ContextCase(IntegrationTestCase):
	def setUp(self):
		self.calls = []
		self.patches = [
			patch.object(cb.frappe, "has_permission", return_value=True),
			patch.object(cb, "_auto_filter_settings", return_value=(True, True)),
			patch.object(cb, "_infer_source_filters", return_value=SPEC),
		]
		for p in self.patches:
			p.start()

	def tearDown(self):
		for p in reversed(self.patches):
			p.stop()

	def _mandatory(self, *names):
		return patch.object(
			cb, "get_mandatory_knowledge", return_value=[{"knowledge_source": n, "max_chunks": 3} for n in names]
		)


class TestAutoFilterWithSkippedSources(_ContextCase):
	def _search(self, query, knowledge_source, top_k, ignore_permissions=False, agent=None, skipped_out=None, filters=None):
		self.calls.append({"source": knowledge_source, "filters": filters, "skipped_out": skipped_out is not None})
		if knowledge_source == "KS-NOT-READY":
			skipped_out.append({"source": knowledge_source, "why": "not_ready"})
			return []
		return [] if filters else [_chunk(knowledge_source)]

	def test_not_searched_source_is_reported_and_not_retried(self):
		with self._mandatory("KS-NOT-READY"), patch.object(cb, "knowledge_search", side_effect=self._search):
			out = cb.build_knowledge_context("Agent", "q")
		self.assertEqual(len(self.calls), 1, "a source that was not searched must not be retried unfiltered")
		self.assertEqual(out["skipped_sources"], [{"source": "KS-NOT-READY", "reason": cb.SKIP_REASONS["not_ready"]}])

	def test_empty_filtered_search_retries_unfiltered_and_passes_skipped_out(self):
		with self._mandatory("KS-OK"), patch.object(cb, "knowledge_search", side_effect=self._search):
			out = cb.build_knowledge_context("Agent", "q")
		self.assertEqual([c["filters"] for c in self.calls], [SPEC, None])
		self.assertTrue(all(c["skipped_out"] for c in self.calls))
		self.assertEqual(out["sources_used"], ["KS-OK"])
		self.assertEqual(out["inferred_filters"], [{"source": "KS-OK", "filters": SPEC, "fallback_used": True}])
		self.assertEqual(out["skipped_sources"], [])


class TestCitationsForParentExpandedPassages(_ContextCase):
	def test_injected_parent_expanded_passage_is_saved_as_a_citation(self):
		expanded = _chunk("KS-P", text="the whole parent section", parent_id="P-1", expanded=True)
		with (
			self._mandatory("KS-P"),
			patch.object(cb, "knowledge_search", return_value=[expanded]),
			patch("huf.ai.knowledge.citations.reserve_citations", return_value=[{"n": 1}]) as reserve,
		):
			out = cb.build_knowledge_context("Agent", "q")
		reserve.assert_called_once_with([expanded])
		self.assertEqual(out["citations"], [{"n": 1}])
		self.assertEqual(out["chunks_used"][0]["parent_id"], "P-1")
		self.assertIn("the whole parent section", out["context_text"])

	def test_citation_failure_never_aborts_the_context(self):
		with (
			self._mandatory("KS-P"),
			patch.object(cb, "knowledge_search", return_value=[_chunk("KS-P")]),
			patch("huf.ai.knowledge.citations.reserve_citations", side_effect=RuntimeError("db down")),
		):
			out = cb.build_knowledge_context("Agent", "q")
		self.assertEqual(out["citations"], [])
		self.assertEqual(out["sources_used"], ["KS-P"])


class TestExternalSecretNeverSerialized(IntegrationTestCase):
	def test_field_is_an_encrypted_password_behind_permlevel(self):
		field = frappe.get_meta("Knowledge Source").get_field("external_secret")
		self.assertEqual(field.fieldtype, "Password")
		self.assertEqual(field.permlevel, 1)
		self.assertEqual(frappe.get_meta("Knowledge Source").get_field("advanced_config").permlevel, 1)

	def test_as_dict_returns_a_placeholder_only(self):
		doc = frappe.new_doc("Knowledge Source")
		doc.knowledge_type = "external_http"
		doc.external_secret = "tok-plaintext-123456"
		data = doc.as_dict()
		self.assertNotIn("tok-plaintext-123456", json.dumps(data, default=str))
		self.assertTrue(set(data["external_secret"]) <= {"*"})
