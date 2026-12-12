# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""``CouchbaseBackend``: knowledge storage on Couchbase vector search."""

import uuid
from typing import Any

import frappe
from frappe import _

from huf.ai.knowledge.filters import (
	FilterCapabilities,
	FilterSpec,
	check_supported,
	combine_scope,
)

from .. import BackendNotInitializedError, ChunkResult
from ..llamaindex_base import LLAMAINDEX_AVAILABLE, LlamaIndexBackend
from . import client, filters, index, ops
from .config import CouchbaseSettings, advanced_config_schema, parse_settings

OVERFETCH = 3
MAX_FETCH = 200


class _SearchPlan:
	"""Search query and the spec every hit is verified against (stands in for ``MetadataFilters``)."""

	def __init__(self, query: dict[str, Any], spec: FilterSpec):
		self.query = query
		self.spec = spec


class CouchbaseBackend(LlamaIndexBackend):
	"""Couchbase search vector index backend for HUF knowledge storage."""

	_backend_type = "couchbase"
	_filter_capabilities = filters.CAPABILITIES
	score_kind = "unknown"  # Couchbase search scores depend on the index similarity; not comparable

	def __init__(self):
		super().__init__()
		self.settings: CouchbaseSettings | None = None
		self.cluster = None

	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		return advanced_config_schema()

	def _check_dependencies(self) -> None:
		if not LLAMAINDEX_AVAILABLE:
			frappe.throw(_("llama-index-core is required for couchbase knowledge sources."))
		client.require_dependencies()

	def _validate_config(self) -> None:
		self.settings = parse_settings(self.config, self.knowledge_source, frappe.local.site)

	def _create_vector_store(self) -> Any:
		settings = self.settings
		try:
			self.cluster = client.connect(settings)
			if settings.auto_create:
				index.ensure_collection(self.cluster, settings)
				index.ensure_primary_index(self.cluster, settings)
				index.create_index(self.cluster, settings)
			return client.new_search_store(self.cluster, settings)
		except Exception as exc:  # noqa: BLE001 - never surface the password
			raise RuntimeError(settings.mask(f"Couchbase connection failed: {exc}")) from None

	# ------------------------------------------------------------------ writes
	def _doc_key(self, chunk_id: str) -> str:
		"""Per-tenant document key so a shared collection cannot overwrite another source's chunk."""
		name = f"huf:{frappe.local.site}:{self.knowledge_source}:{chunk_id}"
		return str(uuid.uuid5(uuid.NAMESPACE_URL, name))

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		prepared = []
		for chunk in chunks or []:
			original = chunk.get("chunk_id") or str(uuid.uuid4())
			prepared.append({**chunk, "chunk_id": self._doc_key(original), "_orig_chunk_id": original})
		return super().add_chunks(prepared)

	def _build_chunk_metadata(self, chunk: dict[str, Any], chunk_id: str) -> dict[str, Any]:
		return {
			"site_name": frappe.local.site,
			"knowledge_source": self.knowledge_source,
			"input_id": chunk["input_id"],
			"input_type": chunk["input_type"],
			"chunk_id": chunk.get("_orig_chunk_id", chunk_id),
			"source_title": chunk.get("source_title"),
			"chunk_index": chunk.get("chunk_index"),
			**(chunk.get("metadata") or {}),
		}

	def _mandatory_scope_pairs(self) -> list[tuple[str, Any]]:
		return [("site_name", frappe.local.site), ("knowledge_source", self.knowledge_source)]

	def _require_ready(self) -> None:
		if not self._initialized or self.cluster is None:
			raise BackendNotInitializedError

	def delete_chunks(self, input_id: str) -> int:
		self._require_ready()
		return ops.delete(self.cluster, self.settings, frappe.local.site, self.knowledge_source, input_id)

	def clear(self) -> None:
		self._require_ready()
		ops.delete(self.cluster, self.settings, frappe.local.site, self.knowledge_source)

	def destroy(self) -> None:
		"""Remove this source's chunks; drop the collection and index too when they are this source's own."""
		self._require_ready()
		self.clear()
		if self.settings.own_collection:
			index.delete_index(self.cluster, self.settings)
			index.drop_collection(self.cluster, self.settings)

	def create_index(self) -> bool:
		"""Create the vector search index (True if created, False if it already existed)."""
		self._require_ready()
		return index.create_index(self.cluster, self.settings)

	def delete_index(self) -> bool:
		"""Drop the vector search index (True if dropped, False if it did not exist)."""
		self._require_ready()
		return index.delete_index(self.cluster, self.settings)

	# ------------------------------------------------------------------ search
	def _build_search_filters(self, filters_arg: Any) -> _SearchPlan:
		spec = FilterSpec.parse(filters_arg)
		check_supported(spec, self.filter_capabilities(), type(self).__name__)
		return self._plan(spec)

	def _spec_to_llama_filters(self, spec: FilterSpec) -> _SearchPlan:
		return self._plan(spec)

	def search_with_filter(self, query: str, top_k: int = 5, spec: Any = None, scope: Any = None):
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		if not query or not query.strip():
			return []
		return self._execute_search(query, top_k, self._plan(combined))

	def _plan(self, spec: FilterSpec) -> _SearchPlan:
		return _SearchPlan(filters.compile_query(spec.root, self._mandatory_scope_pairs()), spec)

	def _verified(self, node: Any, spec: FilterSpec) -> bool:
		meta = dict(node.metadata or {})
		scope_ok = all(meta.get(k) == v for k, v in self._mandatory_scope_pairs())
		return scope_ok and filters.matches(spec.root, meta)

	def _execute_search(self, query: str, top_k: int, llama_filters: Any) -> list[ChunkResult]:
		from llama_index.core.vector_stores import VectorStoreQuery
		from llama_index.core.vector_stores.types import VectorStoreQueryResult

		if not query or not query.strip():
			return []
		self._require_ready()
		plan = llama_filters or self._plan(FilterSpec(None))
		from huf.ai.knowledge.embedding import get_embedding, resolve_embedding_config

		cfg = resolve_embedding_config(self.knowledge_source)
		embedding = get_embedding(
			text=query,
			model=cfg["model"],
			api_key=cfg.get("api_key"),
			api_base=cfg.get("api_base"),
			dimensions=cfg.get("dimensions"),
		)
		fetch = min(max(top_k * OVERFETCH, top_k + 10), MAX_FETCH)
		result = self.vector_store.query(
			VectorStoreQuery(query_embedding=embedding, similarity_top_k=fetch, mode="default"),
			cb_search_options={"query": plan.query, "knn_operator": "and"},
		)
		keep = [i for i, node in enumerate(result.nodes or []) if self._verified(node, plan.spec)][:top_k]
		kept = VectorStoreQueryResult(
			nodes=[result.nodes[i] for i in keep],
			similarities=[result.similarities[i] for i in keep] if result.similarities else None,
			ids=[result.ids[i] for i in keep] if result.ids else None,
		)
		return [self._node_to_chunk_result(node, kept, i) for i, node in enumerate(kept.nodes)]

	def _node_to_chunk_result(self, node, result: Any, index: int) -> ChunkResult:
		chunk = super()._node_to_chunk_result(node, result, index)
		chunk.score_kind = self.score_kind
		return chunk

	def filter_capabilities(self) -> FilterCapabilities:
		return self._filter_capabilities

	# ------------------------------------------------------------------ listing / stats / health
	def get_chunks(self, input_id: str, start: int = 0, limit: int = 20):
		from ..chunk_listing import page_chunks, to_result

		self._require_ready()
		rows = ops.list_rows(self.cluster, self.settings, frappe.local.site, self.knowledge_source, input_id)
		chunks = []
		for row in rows:
			meta = row.get("metadata") or {}
			kept = {k: v for k, v in meta.items() if k in ("chunk_index", "page", "page_end")}
			chunks.append(to_result(meta.get("chunk_id") or row.get("id"), row.get("text"), kept, meta.get("source_title")))
		return page_chunks(chunks, start, limit)

	def get_stats(self) -> dict[str, Any]:
		"""Never includes the username, password or connection string."""
		total = 0
		if self.cluster is not None and self.settings is not None:
			try:
				total = ops.count(self.cluster, self.settings, frappe.local.site, self.knowledge_source)
			except Exception as exc:  # noqa: BLE001
				frappe.logger().warning(f"Couchbase count failed for {self.knowledge_source}: {exc!s}")
		return {
			"backend_type": "couchbase",
			"knowledge_source": self.knowledge_source,
			"collection_name": self.settings.collection if self.settings else None,
			"index_name": self.settings.index_name if self.settings else None,
			"initialized": self._initialized,
			"vector_dimension": self.settings.dimension if self.settings else None,
			"chunk_count": total,
			"size_bytes": 0,
		}

	def test_connection(self) -> tuple[bool, str]:
		"""Connect and ping the bucket without creating or writing anything."""
		settings = self.settings or parse_settings(self.config, self.knowledge_source, frappe.local.site)
		try:
			cluster = self.cluster or client.connect(settings)
			cluster.bucket(settings.bucket).ping()
		except Exception as exc:  # noqa: BLE001
			return (False, settings.mask(str(exc)))
		return (True, "Connected")

	def health_check(self) -> tuple[bool, str]:
		if not self._initialized:
			return (False, "Backend not initialized")
		return self.test_connection()
