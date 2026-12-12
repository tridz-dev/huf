# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Qdrant backend using the LlamaIndex adapter.

HUF resolves and generates embeddings, LlamaIndex owns the vector-store
adapter. Tenant isolation:

* By default every knowledge source gets its own collection named
  ``huf_<site>_<source>`` (sanitized).
* A collection name override may point several sources/sites at one shared
  collection. Every write carries ``site_name`` + ``knowledge_source`` payload
  and every search, delete, count, list and clear is AND-ed with those two
  mandatory filters, so a shared collection never leaks across tenants.
* Payload (keyword) indexes are created for the filterable fields.
"""

import os
import re
import uuid
from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.utils import get_files_path

from huf.ai.knowledge.filters import FilterCapabilities

from . import BackendNotInitializedError, KnowledgeBackend
from .llamaindex_base import COMPARISON_OPERATORS, LLAMAINDEX_AVAILABLE, LlamaIndexBackend

try:
	import qdrant_client
	from llama_index.vector_stores.qdrant import QdrantVectorStore
	from qdrant_client import models as qmodels

	QDRANT_DEPS_AVAILABLE = True
except ImportError:
	QDRANT_DEPS_AVAILABLE = False

MEMORY_URL = ":memory:"
VALID_COLLECTION_NAME = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
PAYLOAD_INDEX_FIELDS = ("site_name", "knowledge_source", "input_id", "input_type")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SCROLL_PAGE = 256
MAX_LISTED = 5000
TIE_BREAK_EXTRA = 10


def sanitize_collection_name(raw: str) -> str:
	"""Reduce arbitrary text to the Qdrant-safe charset ``[A-Za-z0-9_-]``."""
	return re.sub(r"[^A-Za-z0-9_-]", "_", raw or "")


class QdrantBackend(LlamaIndexBackend, KnowledgeBackend):
	"""Qdrant vector backend for HUF knowledge storage."""

	_backend_type = "qdrant"
	_filter_capabilities = FilterCapabilities(
		operators=COMPARISON_OPERATORS,
		supports_or=True,
		typed_numeric=True,
	)

	def __init__(self):
		super().__init__()
		self.url = None
		self.api_key = None
		self.collection_name = None
		self.dimension = 1536
		self.prefer_grpc = False
		self.verify_tls = True
		self.client = None

	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		return [
			{
				"key": "qdrant_url",
				"label": "Qdrant URL",
				"type": "text",
				"default": "http://localhost:6333",
				"help_text": "Qdrant server URL. Use :memory: for an ephemeral in-process store (testing only).",
			},
			{
				"key": "qdrant_api_key",
				"label": "Qdrant API Key",
				"type": "text",
				"default": "",
				"help_text": (
					"API key for Qdrant Cloud/secured servers. Stored in plaintext in Advanced "
					"Configuration; prefer the QDRANT_API_KEY environment variable on shared systems. "
					"Keys are only sent over HTTPS (or to localhost)."
				),
			},
			{
				"key": "qdrant_collection",
				"label": "Collection Name Override",
				"type": "text",
				"default": "",
				"help_text": (
					"Optional collection name (letters, digits, '_' and '-'). Defaults to "
					"huf_<site>_<source>. A shared collection is safe: site and source filters "
					"are always applied."
				),
			},
			{
				"key": "qdrant_prefer_grpc",
				"label": "Prefer gRPC",
				"type": "boolean",
				"default": False,
				"help_text": "Use the gRPC port for operations where supported.",
			},
			{
				"key": "qdrant_verify_tls",
				"label": "Verify TLS",
				"type": "boolean",
				"default": True,
				"help_text": "Verify the server TLS certificate. Disable only for trusted self-signed setups.",
			},
		]

	def _check_dependencies(self) -> None:
		if not LLAMAINDEX_AVAILABLE or not QDRANT_DEPS_AVAILABLE:
			frappe.throw(
				_(
					"llama-index-vector-stores-qdrant is required for qdrant knowledge sources. "
					"Install it with: pip install llama-index-vector-stores-qdrant"
				)
			)

	def _validate_config(self) -> None:
		self.url = (self.config.get("qdrant_url") or "http://localhost:6333").strip()
		self.api_key = (self.config.get("qdrant_api_key") or os.environ.get("QDRANT_API_KEY") or "").strip()
		if self.url != MEMORY_URL:
			parsed = urlparse(self.url)
			if parsed.scheme not in ("http", "https") or not parsed.hostname:
				frappe.throw(_("Qdrant URL must be http(s)://host[:port] or :memory:"))
			if self.api_key and parsed.scheme != "https" and parsed.hostname not in LOCAL_HOSTS:
				frappe.throw(
					_("Refusing to send the Qdrant API key over plain HTTP to a remote host. Use https.")
				)
		self.collection_name = self._resolve_collection_name()
		self.dimension = int(self.config.get("vector_dimension") or 1536)
		if self.dimension <= 0:
			frappe.throw(_("Qdrant vector dimension must be positive"))
		self.prefer_grpc = bool(self.config.get("qdrant_prefer_grpc"))
		verify = self.config.get("qdrant_verify_tls")
		self.verify_tls = True if verify in (None, "") else bool(verify)

	def _resolve_collection_name(self) -> str:
		override = (self.config.get("qdrant_collection") or "").strip()
		name = override or sanitize_collection_name(f"huf_{frappe.local.site}_{self.knowledge_source}")
		if not VALID_COLLECTION_NAME.match(name):
			frappe.throw(
				_("Qdrant collection name '{0}' is invalid. Use 1-200 letters, digits, '_' or '-'.").format(
					name
				)
			)
		return name

	def _create_client(self) -> Any:
		if self.url == MEMORY_URL:
			return qdrant_client.QdrantClient(location=MEMORY_URL)
		kwargs: dict[str, Any] = {"url": self.url, "prefer_grpc": self.prefer_grpc}
		if self.api_key:
			kwargs["api_key"] = self.api_key
		if not self.verify_tls:
			kwargs["verify"] = False
		return qdrant_client.QdrantClient(**kwargs)

	def _create_vector_store(self) -> Any:
		self.client = self._create_client()
		self._ensure_collection()
		return QdrantVectorStore(client=self.client, collection_name=self.collection_name)

	def _ensure_collection(self) -> None:
		"""Create the collection if missing, validate its dimension, ensure payload indexes."""
		if not self.client.collection_exists(self.collection_name):
			self.client.create_collection(
				collection_name=self.collection_name,
				vectors_config=qmodels.VectorParams(size=self.dimension, distance=qmodels.Distance.COSINE),
			)
			self._created_collection = True
		else:
			existing = self._existing_dimension()
			if existing and existing != self.dimension:
				frappe.throw(
					_(
						"Qdrant collection '{0}' has dimension {1}, but this Knowledge Source is "
						"configured for dimension {2}."
					).format(self.collection_name, existing, self.dimension)
				)
		for field in PAYLOAD_INDEX_FIELDS:
			try:
				self.client.create_payload_index(
					collection_name=self.collection_name,
					field_name=field,
					field_schema=qmodels.PayloadSchemaType.KEYWORD,
				)
			except Exception as exc:  # already exists / unsupported in local mode
				frappe.logger().debug(f"Qdrant payload index {field} skipped: {exc!s}")

	def _existing_dimension(self) -> int:
		try:
			params = self.client.get_collection(self.collection_name).config.params.vectors
			if isinstance(params, dict):
				params = next(iter(params.values()), None)
			return int(getattr(params, "size", 0) or 0)
		except Exception:
			return 0

	def _point_id(self, chunk_id: str) -> str:
		"""Qdrant point ids must be UUIDs: derive one per (site, source, chunk).

		Including the tenant keeps a shared collection from letting one tenant's
		chunk id overwrite another's, and keeps re-adding the same chunk idempotent.
		"""
		return str(
			uuid.uuid5(uuid.NAMESPACE_URL, f"huf:{frappe.local.site}:{self.knowledge_source}:{chunk_id}")
		)

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		prepared = []
		for chunk in chunks or []:
			original = chunk.get("chunk_id") or str(uuid.uuid4())
			prepared.append({**chunk, "chunk_id": self._point_id(original), "_orig_chunk_id": original})
		return super().add_chunks(prepared)

	def _build_chunk_metadata(self, chunk: dict[str, Any], chunk_id: str) -> dict[str, Any]:
		chunk_id = chunk.get("_orig_chunk_id", chunk_id)
		return {
			"site_name": frappe.local.site,
			"knowledge_source": self.knowledge_source,
			"input_id": chunk["input_id"],
			"input_type": chunk["input_type"],
			"chunk_id": chunk_id,
			"source_title": chunk.get("source_title"),
			"chunk_index": chunk.get("chunk_index"),
			"char_start": chunk.get("char_start"),
			"char_end": chunk.get("char_end"),
			**(chunk.get("metadata") or {}),
		}

	def _mandatory_scope_pairs(self) -> list[tuple[str, Any]]:
		return [("site_name", frappe.local.site), ("knowledge_source", self.knowledge_source)]

	def _scope_filter(self, input_id: str | None = None) -> Any:
		"""Qdrant Filter pinned to site + source (+ input); the isolation boundary."""
		pairs = list(self._mandatory_scope_pairs())
		if input_id is not None:
			pairs.append(("input_id", input_id))
		return qmodels.Filter(
			must=[qmodels.FieldCondition(key=k, match=qmodels.MatchValue(value=v)) for k, v in pairs]
		)

	def _count_scoped(self, input_id: str | None = None) -> int:
		if not self.client:
			return 0
		try:
			return int(
				self.client.count(
					collection_name=self.collection_name,
					count_filter=self._scope_filter(input_id),
					exact=True,
				).count
			)
		except Exception as exc:
			frappe.logger().warning(f"Qdrant count failed for {self.knowledge_source}: {exc!s}")
			return 0

	def _delete_scoped(self, input_id: str | None = None) -> None:
		self.client.delete(
			collection_name=self.collection_name,
			points_selector=qmodels.FilterSelector(filter=self._scope_filter(input_id)),
		)

	def _execute_search(self, query: str, top_k: int, llama_filters: Any) -> list[Any]:
		"""Over-fetch slightly and break score ties by chunk id so ordering is stable."""
		results = super()._execute_search(query, top_k + TIE_BREAK_EXTRA, llama_filters)
		results.sort(key=lambda r: (-r.score, r.chunk_id))
		return results[:top_k]

	def delete_chunks(self, input_id: str) -> int:
		if not self._initialized:
			raise BackendNotInitializedError
		count = self._count_scoped(input_id)
		if not count:
			return 0
		try:
			self._delete_scoped(input_id)
		except Exception as exc:
			frappe.logger().warning(f"Qdrant delete_chunks error for {input_id}: {exc!s}")
			raise  # swallowing would let a re-index append duplicates
		return count

	def get_chunks(self, input_id: str, start: int = 0, limit: int = 20):
		from .chunk_listing import page_chunks, to_result

		if not self._initialized or not self.client:
			raise BackendNotInitializedError
		chunks, offset = [], None
		while len(chunks) < MAX_LISTED:
			points, offset = self.client.scroll(
				collection_name=self.collection_name,
				scroll_filter=self._scope_filter(input_id),
				limit=SCROLL_PAGE,
				offset=offset,
				with_payload=True,
				with_vectors=False,
			)
			for point in points:
				payload = dict(point.payload or {})
				meta = {k: v for k, v in payload.items() if k in ("chunk_index", "page", "page_end")}
				text = payload.get("text") or payload.get("_node_content_text")
				if text is None:
					text = _node_text(payload)
				chunks.append(
					to_result(
						payload.get("chunk_id") or str(point.id), text, meta, payload.get("source_title")
					)
				)
			if offset is None:
				break
		return page_chunks(chunks, start, limit)

	def clear(self) -> None:
		if not self._initialized:
			raise BackendNotInitializedError
		try:
			# Scoped delete: never drop a collection that other sources/sites may share.
			self._delete_scoped()
		except Exception as exc:
			frappe.logger().warning(f"Qdrant clear error for {self.knowledge_source}: {exc!s}")
			raise

	def get_stats(self) -> dict[str, Any]:
		# The API key is intentionally never included.
		return {
			"backend_type": "qdrant",
			"knowledge_source": self.knowledge_source,
			"collection_name": self.collection_name,
			"initialized": self._initialized,
			"vector_dimension": self.dimension,
			"chunk_count": self._count_scoped(),
			"size_bytes": 0,
		}

	def test_connection(self) -> tuple[bool, str]:
		"""Probe the server without writing anything."""
		try:
			client = self.client or self._create_client()
			client.get_collections()
			return (True, "Connected")
		except Exception as exc:
			return (False, _mask(str(exc), self.api_key))

	def discard_created_collection(self) -> None:
		"""Best-effort: drop the collection only if this instance created it (used by Test connection)."""
		if not getattr(self, "_created_collection", False):
			return
		try:
			self.client.delete_collection(self.collection_name)
			self._created_collection = False
		except Exception as exc:  # noqa: BLE001 - never mask the real result
			frappe.logger().debug(f"Qdrant probe collection cleanup skipped: {exc!s}")

	def health_check(self) -> tuple[bool, str]:
		if not self._initialized:
			return (False, "Backend not initialized")
		return self.test_connection()


def _node_text(payload: dict[str, Any]) -> str | None:
	"""Extract text from a LlamaIndex ``_node_content`` JSON payload."""
	import json

	raw = payload.get("_node_content")
	if not raw:
		return None
	try:
		return json.loads(raw).get("text")
	except (ValueError, AttributeError):
		return None


def _mask(message: str, secret: str | None) -> str:
	return message.replace(secret, "***") if secret else message
