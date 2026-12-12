"""Mandatory ("Always include") knowledge must actually be searched (Track-Item: MANDATORY-FIX)."""

import ast
import inspect
import os
import unittest
from unittest.mock import patch

import frappe

from huf.ai.knowledge import context_builder, retriever

CHUNK = {"chunk_id": "c1", "text": "Refunds take 14 days.", "score": 1.0, "source": "S1", "title": "refund.md", "metadata": {}}


class TestMandatoryContext(unittest.TestCase):
	def _build(self, search):
		with (
			patch.object(context_builder, "get_mandatory_knowledge", return_value=[{"knowledge_source": "S1", "max_chunks": 3}]),
			patch.object(context_builder.frappe, "has_permission", return_value=True),
			patch.object(context_builder, "knowledge_search", search),
		):
			return context_builder.build_knowledge_context("Agent A", "how long do refunds take?")

	def test_working_mandatory_source_is_used_not_skipped(self):
		seen = {}

		def fake(**kw):
			seen.update(kw)
			return [CHUNK]

		out = self._build(fake)
		self.assertEqual(out["sources_used"], ["S1"])
		self.assertFalse(out.get("skipped_sources"))
		self.assertIn("Refunds take 14 days.", out["context_text"])
		self.assertEqual(seen["agent"], "Agent A")
		self.assertFalse(seen["ignore_permissions"])

	def test_row_min_score_and_search_mode_reach_the_search(self):
		seen = {}

		def fake(**kw):
			seen.update(kw)
			return []

		cfg = [{"knowledge_source": "S1", "max_chunks": 3, "min_score": 0.9, "search_mode": "Vector"}]
		with (
			patch.object(context_builder, "get_mandatory_knowledge", return_value=cfg),
			patch.object(context_builder.frappe, "has_permission", return_value=True),
			patch.object(context_builder, "knowledge_search", fake),
		):
			context_builder.build_knowledge_context("Agent A", "how long do refunds take?")
		self.assertEqual(seen["min_score"], 0.9)
		self.assertEqual(seen["mode"], "Vector")

	def test_auto_filter_fallback_retry_keeps_row_min_score_and_mode(self):
		calls = []

		def fake(**kw):
			calls.append(kw)
			return []  # filtered search finds nothing, so the unfiltered retry runs

		cfg = [{"knowledge_source": "S1", "max_chunks": 3, "min_score": 0.999, "search_mode": "Vector"}]
		with (
			patch.object(context_builder, "get_mandatory_knowledge", return_value=cfg),
			patch.object(context_builder.frappe, "has_permission", return_value=True),
			patch.object(context_builder, "knowledge_search", fake),
			patch.object(context_builder, "_auto_filter_settings", return_value=(True, True)),
			patch.object(context_builder, "_infer_source_filters", return_value={"field": "x"}),
		):
			context_builder.build_knowledge_context("Agent A", "how long do refunds take?")
		self.assertEqual(len(calls), 2)
		self.assertIn("filters", calls[0])
		self.assertNotIn("filters", calls[1])
		for call in calls:
			self.assertEqual(call["min_score"], 0.999)
			self.assertEqual(call["mode"], "Vector")

	def test_unset_row_min_score_is_not_forwarded(self):
		seen = {}

		def fake(**kw):
			seen.update(kw)
			return []

		self._build(fake)
		self.assertNotIn("min_score", seen)
		self.assertNotIn("mode", seen)

	def test_failing_source_is_still_skipped_with_a_note(self):
		def boom(**kw):
			raise RuntimeError("backend down")

		with patch.object(context_builder.frappe, "log_error"):
			out = self._build(boom)
		self.assertEqual(out["sources_used"], [])
		self.assertEqual(out["skipped_sources"][0]["source"], "S1")


class TestMandatoryRowSettingsReachRetriever(unittest.TestCase):
	def test_get_mandatory_knowledge_copies_row_min_score_and_search_mode(self):
		row = frappe._dict(
			mode="Mandatory", enabled=1, knowledge_source="S1", priority=1, max_chunks=2, token_budget=500,
			min_score=0.7, search_mode="Hybrid",
		)
		bare = frappe._dict(
			mode="Mandatory", enabled=1, knowledge_source="S2", priority=0, max_chunks=None, token_budget=None,
		)
		agent = frappe._dict(agent_knowledge=[row, bare])
		with patch("huf.ai.agent.draft.context.agent_doc_for", return_value=agent):
			out = retriever.get_mandatory_knowledge("Agent A")
		by = {s["knowledge_source"]: s for s in out}
		self.assertEqual(by["S1"]["min_score"], 0.7)
		self.assertEqual(by["S1"]["search_mode"], "Hybrid")
		self.assertIsNone(by["S2"]["min_score"])
		self.assertIsNone(by["S2"]["search_mode"])


class TestPublicSearchCallContract(unittest.TestCase):
	"""Every call to the public knowledge_search() must only use arguments it accepts (this regressed once)."""

	def test_call_sites_match_signature(self):
		allowed = set(inspect.signature(retriever.knowledge_search).parameters)
		root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # huf/ai
		bad = []
		for dirpath, _dirs, files in os.walk(os.path.dirname(root)):
			if "node_modules" in dirpath or "/public/" in dirpath or "/tests" in dirpath:
				continue
			for f in files:
				if not f.endswith(".py"):
					continue
				path = os.path.join(dirpath, f)
				if f == "context_builder.py":
					continue  # aliases the internal _knowledge_search (it accepts agent/ignore_permissions)
				try:
					tree = ast.parse(open(path).read())
				except (SyntaxError, UnicodeDecodeError):
					continue
				for node in ast.walk(tree):
					if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "knowledge_search":
						extra = {k.arg for k in node.keywords if k.arg} - allowed
						if extra:
							bad.append(f"{os.path.relpath(path)}:{node.lineno} passes {sorted(extra)}")
		self.assertEqual(bad, [])


if __name__ == "__main__":
	unittest.main()
