"""Retrieval-time parent expansion: pure grouping, dedupe, cap, toggle and context budget."""

import unittest

from huf.ai.knowledge import context_builder
from huf.ai.knowledge.retriever import expand_parent_results, expand_parents_enabled


def _hit(source, chunk_id, parent_id, text="child", score=0.9, page=None, page_end=None):
	meta = {"parent_id": parent_id}
	if page is not None:
		meta["page"] = page
		meta["page_end"] = page_end
	return {
		"text": text,
		"title": "Doc",
		"score": score,
		"score_kind": "bm25",
		"norm_score": None,
		"chunk_id": chunk_id,
		"source": source,
		"metadata": meta,
		"ref": None,
	}


class TestExpandParentsEnabled(unittest.TestCase):
	def test_sentence_is_never_expanded(self):
		self.assertFalse(expand_parents_enabled("Sentence"))
		self.assertFalse(expand_parents_enabled(None))
		self.assertFalse(expand_parents_enabled("Sentence", "On"))

	def test_parent_child_defaults_on_and_agent_off_disables(self):
		self.assertTrue(expand_parents_enabled("Parent-Child"))
		self.assertTrue(expand_parents_enabled("Parent-Child", None))
		self.assertTrue(expand_parents_enabled("Parent-Child", "On"))
		self.assertFalse(expand_parents_enabled("Parent-Child", "Off"))


class TestExpandParentResults(unittest.TestCase):
	def setUp(self):
		self.parents = {
			("S1", "P1"): {"text": "PARENT ONE " * 10, "page_start": 1, "page_end": 2},
			("S1", "P2"): {"text": "PARENT TWO", "page_start": 3, "page_end": 3},
		}

	def test_replaces_text_and_keeps_citation_fields(self):
		hits = [_hit("S1", "c1", "P1", text="child one", score=0.9, page=1, page_end=1)]
		out = expand_parent_results(hits, self.parents)
		self.assertEqual(len(out), 1)
		self.assertTrue(out[0]["text"].startswith("PARENT ONE"))
		self.assertEqual(out[0]["chunk_id"], "c1")
		self.assertEqual(out[0]["score"], 0.9)
		self.assertEqual(out[0]["source"], "S1")
		self.assertEqual(out[0]["metadata"]["matched_child_text"], "child one")
		self.assertEqual(out[0]["metadata"]["parent_id"], "P1")
		self.assertTrue(out[0]["metadata"]["parent_expanded"])
		# Child page refs win over the parent's wider range.
		self.assertEqual((out[0]["metadata"]["page"], out[0]["metadata"]["page_end"]), (1, 1))

	def test_parent_page_refs_used_when_child_has_none(self):
		out = expand_parent_results([_hit("S1", "c1", "P2")], self.parents)
		self.assertEqual((out[0]["metadata"]["page"], out[0]["metadata"]["page_end"]), (3, 3))

	def test_dedupes_parent_at_best_child_rank(self):
		hits = [
			_hit("S1", "c1", "P1", text="a", score=0.9),
			_hit("S1", "c2", "P2", text="b", score=0.8),
			_hit("S1", "c3", "P1", text="c", score=0.7),
		]
		out = expand_parent_results(hits, self.parents)
		self.assertEqual([r["chunk_id"] for r in out], ["c1", "c2"])
		self.assertEqual(out[0]["score"], 0.9)

	def test_cap_truncates_parent_text(self):
		out = expand_parent_results([_hit("S1", "c1", "P1")], self.parents, max_chars=10)
		self.assertEqual(out[0]["text"], "PARENT ONE")

	def test_unknown_parent_and_non_expandable_source_pass_through(self):
		hits = [_hit("S1", "c1", "MISSING"), _hit("S2", "c2", "P1"), {**_hit("S1", "c3", None), "metadata": {}}]
		out = expand_parent_results(hits, self.parents, expandable={"S1"})
		self.assertEqual([r["text"] for r in out], ["child", "child", "child"])
		self.assertNotIn("parent_expanded", out[0]["metadata"])

	def test_expandable_filter_limits_to_listed_sources(self):
		out = expand_parent_results([_hit("S1", "c1", "P1")], self.parents, expandable=set())
		self.assertEqual(out[0]["text"], "child")

	def test_input_items_not_mutated(self):
		hit = _hit("S1", "c1", "P1", text="child")
		expand_parent_results([hit], self.parents)
		self.assertEqual(hit["text"], "child")
		self.assertNotIn("matched_child_text", hit["metadata"])

	def test_empty_inputs(self):
		self.assertEqual(expand_parent_results([], self.parents), [])
		self.assertEqual(expand_parent_results([_hit("S1", "c1", "P1")], {}), [_hit("S1", "c1", "P1")])


class TestContextBudgetUsesExpandedText(unittest.TestCase):
	def test_budget_counts_parent_text_and_chunks_report_parent_id(self):
		from unittest.mock import patch

		parent_text = "x" * 400  # 100 tokens at 4 chars/token
		expanded = [{
			"text": parent_text,
			"title": "Doc",
			"chunk_id": "c1",
			"source": "S1",
			"ref": None,
			"metadata": {"parent_id": "P1", "matched_child_text": "tiny"},
		}]
		with patch.object(context_builder, "get_mandatory_knowledge", return_value=[
			{"knowledge_source": "S1", "max_chunks": 5, "token_budget": 2000, "priority": 0}
		]), patch.object(context_builder, "_knowledge_search", return_value=expanded), patch(
			"frappe.has_permission", return_value=True
		), patch("frappe.session") as session:
			session.user = "tester"
			ctx = context_builder.build_knowledge_context("AG", "question", max_tokens=50)
		self.assertEqual(ctx["chunks_used"], [])  # 100 tokens exceed the 50-token budget
		with patch.object(context_builder, "get_mandatory_knowledge", return_value=[
			{"knowledge_source": "S1", "max_chunks": 5, "token_budget": 2000, "priority": 0}
		]), patch.object(context_builder, "_knowledge_search", return_value=expanded), patch(
			"frappe.has_permission", return_value=True
		), patch("frappe.session") as session:
			session.user = "tester"
			ctx = context_builder.build_knowledge_context("AG", "question", max_tokens=500)
		self.assertEqual(ctx["chunks_used"][0]["parent_id"], "P1")
		self.assertIn(parent_text, ctx["context_text"])
