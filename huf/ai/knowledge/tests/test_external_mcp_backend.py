# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Tests for the MCP-backed read-only source and the ExternalKnowledgeBackend base.

Unit classes are pure: the MCP tool is replaced by a fake (``mcp_client.execute_mcp_tool``).
The integration class needs a bench (real permission checks on MCP Server).
"""

import asyncio
import unittest
from typing import ClassVar
from unittest.mock import patch

import frappe

from huf.ai import mcp_client
from huf.ai.knowledge.backends import _BUILTIN_BACKENDS, ChunkResult, KnowledgeBackend
from huf.ai.knowledge.backends.external_http_backend import NotSupportedError
from huf.ai.knowledge.backends.external_mcp_backend import (
	ExternalKnowledgeBackend,
	ExternalMCPBackend,
	MCPSourceError,
)
from huf.ai.knowledge.filters import UnsupportedFilterError

BASE_CONFIG = {
	"mcp_server": "Catalog MCP",
	"tool_name": "search_catalog",
	"argument_template": {"q": "{query}", "limit": "{top_k}"},
	"response_mapping": {"results": "$.hits", "content": "$.text", "score": "$.score", "url": "$.link"},
}

STRUCTURED = {
	"hits": [
		{"text": "alpha", "score": 0.2, "link": "https://x/a"},
		{"text": "beta", "score": 0.9},
		{"text": ""},
	]
}


def _backend(**overrides) -> ExternalMCPBackend:
	cfg = ExternalMCPBackend.validate_config({**BASE_CONFIG, **overrides})
	backend = ExternalMCPBackend()
	backend.config = cfg
	backend.knowledge_source = "Catalog"
	backend.score_kind = cfg["score_kind"]
	backend._calls_left = cfg["call_budget"]
	backend._initialized = True
	return backend


class TestMCPConfigValidation(unittest.TestCase):
	def test_defaults_and_normalisation(self):
		cfg = ExternalMCPBackend.validate_config(
			{"mcp_server": "S", "tool_name": "t", "response_mapping": '{"results":"$.r","content":"$.c"}'}
		)
		self.assertEqual(cfg["timeout_ms"], 5000)
		self.assertEqual(cfg["call_budget"], 50)
		self.assertEqual(cfg["argument_template"], {"query": "{query}", "top_k": "{top_k}"})
		self.assertEqual(cfg["response_mapping"]["content"], "$.c")

	def test_errors_are_actionable(self):
		cases = {
			"mcp_server is required": {**BASE_CONFIG, "mcp_server": ""},
			"tool_name is required": {**BASE_CONFIG, "tool_name": " "},
			"{query} placeholder": {**BASE_CONFIG, "argument_template": {"q": "{top_k}"}},
			"unknown placeholders: user": {
				**BASE_CONFIG,
				"argument_template": {"q": "{query}", "u": "{user}"},
			},
			"results is required": {**BASE_CONFIG, "response_mapping": {"content": "$.t"}},
			"unknown key 'bogus'": {
				**BASE_CONFIG,
				"response_mapping": {"results": "$.r", "content": "$.t", "bogus": "$.x"},
			},
			"timeout_ms must be between": {**BASE_CONFIG, "timeout_ms": 5},
			"call_budget must be between": {**BASE_CONFIG, "call_budget": 0},
			"score_kind must be one of": {**BASE_CONFIG, "score_kind": "magic"},
			"not valid JSON": {**BASE_CONFIG, "argument_template": "{nope"},
		}
		for fragment, cfg in cases.items():
			with self.subTest(fragment=fragment), self.assertRaisesRegex(ValueError, fragment):
				ExternalMCPBackend.validate_config(cfg)

	def test_no_credential_fields_in_schema(self):
		keys = {f["key"] for f in ExternalMCPBackend.get_advanced_config_schema()}
		self.assertTrue({"mcp_server", "tool_name", "argument_template", "response_mapping"} <= keys)
		self.assertFalse(keys & {"token", "secret", "api_key", "headers", "password"})


class TestMCPSearch(unittest.TestCase):
	def _fake(self, payload=None, error=None):
		calls = []

		async def fake_execute(server_name, tool_name, arguments, approved=False):
			calls.append((server_name, tool_name, arguments))
			if error:
				return {"error": error, "success": False}
			return {"content": [], "structuredContent": payload if payload is not None else STRUCTURED}

		return fake_execute, calls

	def test_maps_structured_payload_and_skips_empty(self):
		backend = _backend()
		fake, calls = self._fake()
		with patch.object(mcp_client, "execute_mcp_tool", fake):
			results = backend.search("refund policy", top_k=5)
		self.assertEqual(calls, [("Catalog MCP", "search_catalog", {"q": "refund policy", "limit": 5})])
		self.assertEqual([r.text for r in results], ["beta", "alpha"])
		self.assertEqual(results[1].ref, "https://x/a")
		self.assertEqual(results[0].source, "Catalog")
		self.assertTrue(all(isinstance(r, ChunkResult) for r in results))

	def test_text_json_payload_is_parsed(self):
		backend = _backend()

		async def fake(server_name, tool_name, arguments, approved=False):
			import json as _j

			return {"content": [{"type": "text", "text": _j.dumps(STRUCTURED)}]}

		with patch.object(mcp_client, "execute_mcp_tool", fake):
			self.assertEqual(len(backend.search("x")), 2)

	def test_top_k_respected(self):
		backend = _backend()
		fake, _ = self._fake()
		with patch.object(mcp_client, "execute_mcp_tool", fake):
			self.assertEqual(len(backend.search("x", top_k=1)), 1)

	def test_empty_query_makes_no_call(self):
		backend = _backend()
		fake, calls = self._fake()
		with patch.object(mcp_client, "execute_mcp_tool", fake):
			self.assertEqual(backend.search("   "), [])
		self.assertEqual(calls, [])

	def test_error_result_raises_and_never_maps(self):
		backend = _backend()
		fake, _ = self._fake(error="Permission denied: no access")
		with (
			patch.object(mcp_client, "execute_mcp_tool", fake),
			self.assertRaisesRegex(MCPSourceError, "Permission denied"),
		):
			backend.search("x")

	def test_timeout_is_enforced(self):
		backend = _backend(timeout_ms=100)

		async def slow(server_name, tool_name, arguments, approved=False):
			await asyncio.sleep(2)
			return {"structuredContent": STRUCTURED}

		with (
			patch.object(mcp_client, "execute_mcp_tool", slow),
			self.assertRaisesRegex(MCPSourceError, "timed out"),
		):
			backend.search("x")

	def test_call_budget_caps_calls(self):
		backend = _backend(call_budget=2)
		fake, calls = self._fake()
		with patch.object(mcp_client, "execute_mcp_tool", fake):
			backend.search("a")
			backend.search("b")
			with self.assertRaisesRegex(MCPSourceError, "call budget exhausted"):
				backend.search("c")
		self.assertEqual(len(calls), 2)

	def test_filters_rejected_because_source_declares_none(self):
		backend = _backend()
		with self.assertRaises(UnsupportedFilterError):
			backend.search("x", filters={"field": "dept", "op": "eq", "value": "HR"})

	def test_writes_are_rejected(self):
		backend = _backend()
		with self.assertRaises(NotSupportedError):
			backend.add_chunks([{"text": "x"}])
		with self.assertRaises(NotSupportedError):
			backend.delete_chunks("input-1")
		with self.assertRaises(NotSupportedError):
			backend.clear()
		self.assertTrue(backend.get_stats()["read_only"])


class TestMCPClientHelpers(unittest.TestCase):
	def test_extract_payload_variants(self):
		self.assertEqual(mcp_client.extract_tool_payload({"structuredContent": {"a": 1}}), {"a": 1})
		self.assertEqual(
			mcp_client.extract_tool_payload({"content": [{"type": "text", "text": '{"a": 2}'}]}), {"a": 2}
		)
		self.assertEqual(
			mcp_client.extract_tool_payload({"content": [{"type": "text", "text": "plain"}]}), "plain"
		)
		self.assertIsNone(mcp_client.extract_tool_payload({"content": []}))

	def test_extract_payload_errors(self):
		for bad in ({"error": "boom", "success": False}, {"isError": True, "content": []}, "not-a-dict"):
			with self.subTest(bad=bad), self.assertRaises(mcp_client.MCPToolError):
				mcp_client.extract_tool_payload(bad)

	def test_call_sync_runs_and_bounds(self):
		async def ok(server_name, tool_name, arguments, approved=False):
			return {"args": [server_name, tool_name, arguments]}

		with patch.object(mcp_client, "execute_mcp_tool", ok):
			self.assertEqual(
				mcp_client.call_mcp_tool_sync("S", "t", {"q": 1}, 1)["args"], ["S", "t", {"q": 1}]
			)

	def test_call_sync_from_running_loop_uses_helper_thread(self):
		async def ok(server_name, tool_name, arguments, approved=False):
			return {"ok": True}

		async def outer():
			return mcp_client.call_mcp_tool_sync("S", "t", {})

		with patch.object(mcp_client, "execute_mcp_tool", ok):
			self.assertEqual(asyncio.run(outer()), {"ok": True})


class _CatalogBackend(ExternalKnowledgeBackend):
	"""Sample custom Python backend used to check the read-only conformance subset."""

	backend_type = "catalog_sample"

	ROWS: ClassVar[list[ChunkResult]] = [
		ChunkResult(chunk_id="1", text="Leave policy: 20 days", score=0.9),
		ChunkResult(chunk_id="2", text="Travel policy", score=0.4),
		ChunkResult(chunk_id="3", text="Expense policy", score=0.7),
	]

	def initialize(self, knowledge_source, config):
		self.knowledge_source = knowledge_source
		self.config = dict(config or {})
		self._initialized = True

	def _search(self, query, top_k, filters):
		hits = [r for r in self.ROWS if query.lower().split()[0] in r.text.lower()] or list(self.ROWS)
		return sorted(hits, key=lambda r: r.score, reverse=True)[:top_k]


class TestExternalKnowledgeBaseConformance(unittest.TestCase):
	def _loaded(self):
		b = _CatalogBackend()
		b.initialize("Catalog Sample", {})
		return b

	def test_is_knowledge_backend_and_read_only(self):
		b = self._loaded()
		self.assertIsInstance(b, KnowledgeBackend)
		self.assertTrue(b.read_only)
		self.assertTrue(b.get_stats()["read_only"])

	def test_writes_raise(self):
		b = self._loaded()
		with self.assertRaises(NotSupportedError):
			b.add_chunks([])
		with self.assertRaises(NotSupportedError):
			b.delete_chunks("1")
		with self.assertRaises(NotSupportedError):
			b.clear()

	def test_search_honours_top_k_and_ordering(self):
		b = self._loaded()
		hits = b.search("policy", top_k=2)
		self.assertEqual(len(hits), 2)
		self.assertGreaterEqual(hits[0].score, hits[1].score)

	def test_empty_query_returns_nothing(self):
		self.assertEqual(self._loaded().search("  "), [])

	def test_unsupported_filter_is_refused_not_dropped(self):
		with self.assertRaises(UnsupportedFilterError):
			self._loaded().search("policy", filters={"field": "dept", "op": "eq", "value": "HR"})

	def test_uninitialised_raises(self):
		from huf.ai.knowledge.backends import BackendNotInitializedError

		with self.assertRaises(BackendNotInitializedError):
			_CatalogBackend().search("x")

	def test_registration_shape_for_hooks(self):
		self.assertNotIn("catalog_sample", _BUILTIN_BACKENDS)
		self.assertEqual(ExternalMCPBackend.get_advanced_config_schema()[0]["key"], "mcp_server")


class TestMCPSourceIntegration(unittest.TestCase):
	"""Needs a bench: MCP Server permission checks and source initialisation."""

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_initialize_rejects_missing_mcp_server(self):
		backend = ExternalMCPBackend()
		with self.assertRaises(frappe.ValidationError):
			backend.initialize("Missing MCP Source", {**BASE_CONFIG, "mcp_server": "No Such MCP Server 9f3"})

	def test_permission_denied_for_user_without_mcp_read(self):
		frappe.set_user("Guest")
		with self.assertRaises(mcp_client.MCPToolError):
			mcp_client.extract_tool_payload(
				mcp_client.call_mcp_tool_sync("No Such MCP Server 9f3", "search", {"query": "x"}, 5)
			)

	def test_permission_denied_surfaces_through_backend(self):
		frappe.set_user("Guest")
		backend = _backend(mcp_server="No Such MCP Server 9f3")
		with self.assertRaises(MCPSourceError):
			backend.search("x")


class TestExternalMCPWiring(unittest.TestCase):
	def test_registered_and_selectable(self):
		import json
		import os

		self.assertIn("external_mcp", _BUILTIN_BACKENDS)
		path = os.path.join(
			os.path.dirname(__file__), "..", "..", "..", "huf", "doctype", "knowledge_source", "knowledge_source.json"
		)
		with open(path) as f:
			fields = {fld["fieldname"]: fld for fld in json.load(f)["fields"]}
		self.assertIn("external_mcp", fields["knowledge_type"]["options"].split("\n"))
