# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Read-only knowledge sources backed by an MCP tool (``knowledge_type="external_mcp"``).

Two pieces live here:

* ``ExternalKnowledgeBackend``: a read-only base class for any backend whose content is
  managed elsewhere. Writes raise ``NotSupportedError``; subclasses implement ``_search``.
* ``ExternalMCPBackend``: calls one configured tool on an MCP Server (``mcp_server`` +
  ``tool_name``), builds the tool arguments from a JSON template and maps the tool's answer
  to ``ChunkResult`` through JSONPath (``response_mapping``).

Security
	* Credentials are never stored on the source: the MCP Server document and the existing
	  connection resolver own OAuth tokens and headers.
	* Every call goes through ``mcp_client.execute_mcp_tool``, so the ``read`` permission on
	  the MCP Server and the "Requires Approval" gate are enforced there.
	* Each call has a timeout; a per-source call budget caps calls per backend instance
	  (one instance serves one request).
	* Tool results are data, not instructions; they are mapped, never executed.
"""

import json
import re
from typing import Any

import frappe
from frappe import _

from huf.ai import mcp_client
from huf.ai.knowledge.filters import NO_FILTERS, FilterSpec, check_supported, combine_scope

from .. import BackendNotInitializedError, ChunkResult, KnowledgeBackend
from ..external_http_backend import (
	NotSupportedError,
	_first,
	_parse_path,
	_substitute,
	jsonpath_get,
	spec_to_dict,
)

DEFAULT_TIMEOUT_MS = 5000
MAX_TIMEOUT_MS = 30000
DEFAULT_CALL_BUDGET = 50
MAX_CALL_BUDGET = 1000
SCORE_KINDS = ("cosine", "distance", "bm25", "rrf", "rerank", "unknown")
ARGUMENT_PLACEHOLDERS = ("query", "top_k", "filters")
MAPPING_KEYS = ("results", "content", "score", "title", "url", "id", "metadata")
_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")


class MCPSourceError(RuntimeError):
	"""The MCP-backed source could not answer (message is short and safe to show)."""


class ExternalKnowledgeBackend(KnowledgeBackend):
	"""Read-only base for backends whose content is managed by another system.

	Provides the write-rejecting methods, read-only stats, the "no filters" default and the
	``search`` / ``search_with_filter`` entry points. Subclasses implement ``initialize`` and
	``_search(query, top_k, filters)`` (``filters`` is the flat JSON AST of the typed spec).
	"""

	read_only = True
	backend_type = "external"
	score_kind = "unknown"

	def __init__(self):
		self.knowledge_source: str | None = None
		self.config: dict[str, Any] = {}
		self._initialized = False

	def _require_init(self) -> None:
		if not self._initialized:
			raise BackendNotInitializedError()

	# --- read-only writes ---------------------------------------------------

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		raise NotSupportedError(
			f"{self.backend_type} sources are read-only; content is managed by the external system"
		)

	def delete_chunks(self, input_id: str) -> int:
		raise NotSupportedError(f"{self.backend_type} sources are read-only")

	def clear(self) -> None:
		raise NotSupportedError(f"{self.backend_type} sources are read-only")

	def get_stats(self) -> dict[str, Any]:
		return {"backend_type": self.backend_type, "read_only": True, "chunk_count": 0, "size_bytes": 0}

	# --- search -------------------------------------------------------------

	def filter_capabilities(self):
		return NO_FILTERS

	def search(self, query: str, top_k: int = 5, filters: dict[str, Any] | None = None) -> list[ChunkResult]:
		self._require_init()
		spec = FilterSpec.parse(filters)
		check_supported(spec, self.filter_capabilities(), type(self).__name__)
		return self._run(query, top_k, spec_to_dict(spec))

	def search_with_filter(self, query: str, top_k: int = 5, spec: Any = None, scope: Any = None):
		self._require_init()
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		return self._run(query, top_k, spec_to_dict(combined))

	def _run(self, query: str, top_k: int, filters: dict) -> list[ChunkResult]:
		if not query or not str(query).strip():
			return []
		return self._search(query, int(top_k), filters)

	def _search(self, query: str, top_k: int, filters: dict) -> list[ChunkResult]:
		raise NotImplementedError


class ExternalMCPBackend(ExternalKnowledgeBackend):
	"""Read-only retrieval through one tool of a configured MCP Server."""

	backend_type = "external_mcp"

	def __init__(self):
		super().__init__()
		self._calls_left = 0

	# --- config -------------------------------------------------------------

	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		return [
			{
				"key": "mcp_server",
				"label": "MCP Server",
				"type": "text",
				"default": "",
				"help_text": "Name of an MCP Server document. Credentials are resolved from it at call time.",
			},
			{
				"key": "tool_name",
				"label": "Tool Name",
				"type": "text",
				"default": "",
				"help_text": "Name of the search tool exposed by that MCP server.",
			},
			{
				"key": "argument_template",
				"label": "Argument Template (JSON)",
				"type": "text",
				"default": '{"query": "{query}", "top_k": "{top_k}"}',
				"help_text": "Tool arguments. Placeholders: {query} {top_k} {filters}.",
			},
			{
				"key": "response_mapping",
				"label": "Response Mapping (JSON)",
				"type": "text",
				"default": '{"results": "$.results", "content": "$.text", "score": "$.score"}',
				"help_text": "JSONPath over the tool result (structured content, or its JSON text). results and content are required.",
			},
			{
				"key": "timeout_ms",
				"label": "Timeout (ms)",
				"type": "number",
				"default": DEFAULT_TIMEOUT_MS,
				"min": 100,
				"max": MAX_TIMEOUT_MS,
			},
			{
				"key": "call_budget",
				"label": "Max Tool Calls per Request",
				"type": "number",
				"default": DEFAULT_CALL_BUDGET,
				"min": 1,
				"max": MAX_CALL_BUDGET,
			},
			{
				"key": "score_kind",
				"label": "Score Kind",
				"type": "select",
				"default": "unknown",
				"options": list(SCORE_KINDS),
			},
		]

	@staticmethod
	def _as_obj(value: Any, name: str, kind: type) -> Any:
		if isinstance(value, str):
			try:
				value = json.loads(value) if value.strip() else None
			except json.JSONDecodeError as exc:
				raise ValueError(f"{name} is not valid JSON: {exc.msg}") from exc
		if value is not None and not isinstance(value, kind):
			raise ValueError(f"{name} must be a JSON {kind.__name__}")
		return value

	@classmethod
	def validate_config(cls, config: dict[str, Any]) -> dict[str, Any]:
		"""Return the normalised config or raise ``ValueError`` (pure; no database access)."""
		cfg = dict(config or {})
		server = str(cfg.get("mcp_server") or "").strip()
		if not server:
			raise ValueError("mcp_server is required (name of an MCP Server)")
		tool = str(cfg.get("tool_name") or "").strip()
		if not tool:
			raise ValueError("tool_name is required")

		template = cls._as_obj(cfg.get("argument_template"), "argument_template", dict)
		if template is None:
			template = {"query": "{query}", "top_k": "{top_k}"}
		placeholders = set(_PLACEHOLDER_RE.findall(json.dumps(template)))
		if "query" not in placeholders:
			raise ValueError("argument_template must contain the {query} placeholder")
		unknown = sorted(placeholders - set(ARGUMENT_PLACEHOLDERS))
		if unknown:
			raise ValueError(f"argument_template has unknown placeholders: {', '.join(unknown)}")

		mapping = cls._as_obj(cfg.get("response_mapping"), "response_mapping", dict)
		if not mapping:
			raise ValueError("response_mapping is required (needs at least 'results' and 'content')")
		for key in ("results", "content"):
			if not mapping.get(key):
				raise ValueError(f"response_mapping.{key} is required")
		for key, path in mapping.items():
			if key not in MAPPING_KEYS:
				raise ValueError(f"response_mapping has unknown key {key!r}")
			try:
				_parse_path(path)
			except ValueError as exc:
				raise ValueError(f"response_mapping.{key}: {exc}") from exc

		try:
			timeout = int(DEFAULT_TIMEOUT_MS if cfg.get("timeout_ms") is None else cfg["timeout_ms"])
			budget = int(DEFAULT_CALL_BUDGET if cfg.get("call_budget") is None else cfg["call_budget"])
		except (TypeError, ValueError) as exc:
			raise ValueError("timeout_ms and call_budget must be integers") from exc
		if not 100 <= timeout <= MAX_TIMEOUT_MS:
			raise ValueError(f"timeout_ms must be between 100 and {MAX_TIMEOUT_MS}")
		if not 1 <= budget <= MAX_CALL_BUDGET:
			raise ValueError(f"call_budget must be between 1 and {MAX_CALL_BUDGET}")
		kind = str(cfg.get("score_kind") or "unknown")
		if kind not in SCORE_KINDS:
			raise ValueError(f"score_kind must be one of: {', '.join(SCORE_KINDS)}")

		cfg.update(
			mcp_server=server,
			tool_name=tool,
			argument_template=template,
			response_mapping=mapping,
			timeout_ms=timeout,
			call_budget=budget,
			score_kind=kind,
		)
		return cfg

	# --- lifecycle ----------------------------------------------------------

	def initialize(self, knowledge_source: str, config: dict[str, Any]) -> None:
		try:
			self.config = self.validate_config(config)
		except ValueError as exc:
			frappe.throw(_("External MCP source '{0}': {1}").format(knowledge_source, str(exc)))
		if not frappe.db.exists("MCP Server", self.config["mcp_server"]):
			frappe.throw(
				_("External MCP source '{0}': MCP Server '{1}' does not exist").format(
					knowledge_source, self.config["mcp_server"]
				)
			)
		self.knowledge_source = knowledge_source
		self.score_kind = self.config["score_kind"]
		self._calls_left = self.config["call_budget"]
		self._initialized = True

	# --- search -------------------------------------------------------------

	def _search(self, query: str, top_k: int, filters: dict) -> list[ChunkResult]:
		if self._calls_left <= 0:
			raise MCPSourceError(f"External MCP source '{self.knowledge_source}': call budget exhausted")
		self._calls_left -= 1
		arguments = _substitute(
			self.config["argument_template"], {"query": query, "top_k": top_k, "filters": filters or {}}
		)
		timeout_s = self.config["timeout_ms"] / 1000.0
		try:
			raw = mcp_client.call_mcp_tool_sync(
				self.config["mcp_server"], self.config["tool_name"], arguments, timeout_seconds=timeout_s
			)
			payload = mcp_client.extract_tool_payload(raw)
		except TimeoutError as exc:
			raise MCPSourceError(f"External MCP source '{self.knowledge_source}': timed out") from exc
		except mcp_client.MCPToolError as exc:
			raise MCPSourceError(f"External MCP source '{self.knowledge_source}': {exc}") from exc
		return self.map_results(payload, top_k)

	def map_results(self, payload: Any, top_k: int) -> list[ChunkResult]:
		"""Map a tool payload to ``ChunkResult`` rows (empty content is skipped)."""
		m = self.config["response_mapping"]
		found = jsonpath_get(payload, m["results"])
		items = found[0] if len(found) == 1 and isinstance(found[0], list) else found
		results: list[ChunkResult] = []
		for idx, item in enumerate(items):
			content = _first(item, m["content"])
			if content is None or not str(content).strip():
				continue
			try:
				raw_score = _first(item, m.get("score"))
				score = float(raw_score) if raw_score is not None else 0.0
			except (TypeError, ValueError):
				score = 0.0
			meta = _first(item, m.get("metadata"))
			meta = dict(meta) if isinstance(meta, dict) else {}
			url = _first(item, m.get("url"))
			ident = _first(item, m.get("id"))
			title = _first(item, m.get("title"))
			if url:
				meta.setdefault("source_url", str(url))
			results.append(
				ChunkResult(
					chunk_id=str(ident) if ident is not None else f"{self.knowledge_source}:{idx}",
					text=str(content),
					title=str(title) if title is not None else None,
					score=score,
					source=self.knowledge_source,
					metadata=meta or None,
					ref=str(url) if url else None,
					score_kind=self.score_kind,
				)
			)
		reverse = self.score_kind != "distance"
		results.sort(key=lambda r: r.score, reverse=reverse)
		return results[:top_k]
