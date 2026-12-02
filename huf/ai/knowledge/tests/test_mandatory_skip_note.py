"""Every skipped Mandatory source is recorded with a plain reason (Track-Item: L25-MANDATORY-SKIP)."""

import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from huf.ai.knowledge import citations, context_builder, retriever

CHUNK = {"chunk_id": "c1", "text": "Refunds take 14 days.", "score": 0.9, "source": "S1", "title": "refund.md", "ref": None}


def _source(status="Ready", disabled=0):
	return SimpleNamespace(status=status, disabled=disabled, knowledge_type="zvec", get=lambda key, default=None: default)


class TestEverySkipReason(unittest.TestCase):
	"""Real run_search + context builder, only the source record is mocked."""

	def _run(self, source, allowed=True):
		with (
			patch.object(context_builder, "get_mandatory_knowledge", return_value=[{"knowledge_source": "S1", "max_chunks": 3}]),
			patch.object(context_builder.frappe, "has_permission", return_value=True),  # builder check passes
			patch.object(retriever.frappe, "has_permission", side_effect=lambda *a, **k: allowed),
			patch.object(retriever.frappe, "get_doc", return_value=source),
			patch.object(retriever, "_log_outcome"),
			patch.object(retriever.frappe, "log_error"),
			patch.object(retriever.frappe, "logger"),
			patch.object(retriever.frappe, "session", SimpleNamespace(user="u"), create=True),
			patch.object(retriever.frappe, "flags", SimpleNamespace(), create=True),
			patch.object(retriever, "get_backend", side_effect=RuntimeError("down")),
		):
			return context_builder.build_knowledge_context("Agent A", "refund time?")

	def test_status_error_is_noted(self):
		out = self._run(_source(status="Error"))
		self.assertEqual(out["skipped_sources"], [{"source": "S1", "reason": context_builder.SKIP_REASONS["not_ready"]}])

	def test_disabled_is_noted(self):
		out = self._run(_source(disabled=1))
		self.assertEqual(out["skipped_sources"][0]["reason"], context_builder.SKIP_REASONS["disabled"])

	def test_no_permission_is_noted(self):
		out = self._run(_source(), allowed=False)
		self.assertEqual(out["skipped_sources"][0]["reason"], context_builder.SKIP_REASONS["permission"])

	def test_search_failure_is_noted(self):
		out = self._run(_source())
		self.assertEqual(out["skipped_sources"][0]["reason"], context_builder.SKIP_REASONS["error"])

	def test_reasons_are_plain_text(self):
		for text in context_builder.SKIP_REASONS.values():
			self.assertNotRegex(text, r"Error|Exception|Traceback|_")

	def test_ready_source_is_not_noted(self):
		def fake(**kw):
			return [CHUNK]

		with (
			patch.object(context_builder, "get_mandatory_knowledge", return_value=[{"knowledge_source": "S1", "max_chunks": 3}]),
			patch.object(context_builder.frappe, "has_permission", return_value=True),
			patch.object(context_builder, "_knowledge_search", fake),
			patch.object(context_builder.frappe, "flags", SimpleNamespace(), create=True),
		):
			out = context_builder.build_knowledge_context("Agent A", "q")
		self.assertEqual(out["skipped_sources"], [])
		self.assertEqual(out["sources_used"], ["S1"])


class TestInjectedCitations(unittest.TestCase):
	def test_injected_chunks_are_persisted_as_citations(self):
		with (
			patch.object(context_builder, "get_mandatory_knowledge", return_value=[{"knowledge_source": "S1", "max_chunks": 3}]),
			patch.object(context_builder.frappe, "has_permission", return_value=True),
			patch.object(context_builder, "_knowledge_search", lambda **kw: [CHUNK]),
			patch.object(context_builder.frappe, "flags", SimpleNamespace(), create=True),
			patch.object(citations, "reserve_citations", wraps=citations.reserve_citations) as spy,
		):
			out = context_builder.build_knowledge_context("Agent A", "q")
		spy.assert_called_once()
		self.assertEqual(out["citations"][0]["source"], "S1")
		self.assertEqual(out["citations"][0]["n"], 1)


class TestBothPathsRecordTheNote(unittest.TestCase):
	def test_queued_and_streaming_paths_persist_skipped_sources(self):
		src = open(__import__("huf.ai.agent.integration", fromlist=["x"]).__file__).read()
		hits = re.findall(r'db_set\("knowledge_sources_skipped", json\.dumps\(knowledge_context\["skipped_sources"\]\)\)', src)
		self.assertEqual(len(hits), 2)
