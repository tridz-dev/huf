"""
Knowledge Backend Abstraction

This module provides a unified interface for knowledge storage backends.
Built-in backends (keys of ``_BUILTIN_BACKENDS``): sqlite_fts (keyword), sqlite_vec and sqlite_hybrid (RRF),
chroma, pgvector, zvec, weaviate, faiss, pinecone, qdrant, couchbase, elasticsearch and opensearch (vector). The redis backend is registered in
``huf/hooks.py`` (``huf_knowledge_backends``), not in ``_BUILTIN_BACKENDS``.

"""

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import frappe
from frappe import _

from huf.ai.knowledge.filters import (  # noqa: F401  (re-exported for backends)
	LEGACY_EQUALITY,
	FilterCapabilities,
	FilterSpec,
	InvalidFilterError,
	UnsupportedFilterError,
	check_supported,
	combine_scope,
)

# Built-in backend registry. Hooked backends are merged on top per request.
_BUILTIN_BACKENDS = {
	"sqlite_fts": "huf.ai.knowledge.backends.sqlite_fts.SQLiteFTSBackend",
	"sqlite_vec": "huf.ai.knowledge.backends.sqlite_vec_backend.SQLiteVecBackend",
	"sqlite_hybrid": "huf.ai.knowledge.backends.sqlite_hybrid.SQLiteHybridBackend",
	"chroma": "huf.ai.knowledge.backends.chroma_backend.ChromaBackend",
	"pgvector": "huf.ai.knowledge.backends.pgvector_backend.PGVectorBackend",
	"zvec": "huf.ai.knowledge.backends.zvec_backend.ZvecBackend",
	"weaviate": "huf.ai.knowledge.backends.weaviate_backend.WeaviateBackend",
	"faiss": "huf.ai.knowledge.backends.faiss_backend.FaissBackend",
	"pinecone": "huf.ai.knowledge.backends.pinecone_backend.PineconeBackend",
	"qdrant": "huf.ai.knowledge.backends.qdrant_backend.QdrantBackend",
	"couchbase": "huf.ai.knowledge.backends.couchbase_backend.CouchbaseBackend",
	"elasticsearch": "huf.ai.knowledge.backends.elasticsearch_backend.ElasticsearchBackend",
	"opensearch": "huf.ai.knowledge.backends.opensearch_backend.OpenSearchBackend",
	"external_http": "huf.ai.knowledge.backends.external_http_backend.ExternalHTTPBackend",
	"external_mcp": "huf.ai.knowledge.backends.external_mcp_backend.ExternalMCPBackend",
}

# What each built-in backend's ``ChunkResult.score`` means (see ``ai/knowledge/scoring.py``).
# Hooked backends declare a ``score_kind`` class attribute instead.
BUILTIN_SCORE_KINDS = {
	"sqlite_fts": "bm25",
	"sqlite_vec": "distance",
	"sqlite_hybrid": "rrf",
	"chroma": "cosine",
	"pgvector": "cosine",
	"zvec": "cosine",
	"weaviate": "cosine",
	"faiss": "distance",
	"pinecone": "cosine",
	"qdrant": "cosine",
}


def score_kind_for(knowledge_type: str | None, config: dict[str, Any] | None = None, backend_class=None) -> str:
	"""Score kind of results from ``knowledge_type``; ``unknown`` when it cannot be established."""
	config = config or {}
	if knowledge_type == "pgvector" and (config.get("distance_metric") or "cosine") != "cosine":
		return "unknown"
	if knowledge_type == "zvec":
		metric = (config.get("zvec_metric_type") or "cosine").lower()
		return {"cosine": "cosine", "l2": "distance"}.get(metric, "unknown")
	if knowledge_type in BUILTIN_SCORE_KINDS:
		return BUILTIN_SCORE_KINDS[knowledge_type]
	declared = getattr(backend_class, "score_kind", None)
	return declared if isinstance(declared, str) and declared else "unknown"


_SAFE_FILTER_KEY = re.compile(r"^[A-Za-z0-9_]+$")


def validate_filter_key(key: str) -> str:
	"""Validate metadata filter keys before they are interpolated into SQL JSON paths."""
	key = key if isinstance(key, str) else None
	if not _SAFE_FILTER_KEY.match(key or ""):
		raise ValueError(f"Invalid filter key: {key!r}")
	return key


@dataclass
class ChunkResult:
	"""Result from a knowledge search."""

	chunk_id: str
	text: str
	title: str | None = None
	score: float = 0.0
	source: str | None = None
	metadata: dict[str, Any] | None = None
	ref: str | None = None  # record/URL reference for citations
	score_kind: str | None = None  # cosine|distance|bm25|rrf|rerank|unknown (see scoring.py)
	norm_score: float | None = None  # 0..1, comparable across kinds (None = not comparable)


class BackendNotInitializedError(RuntimeError):
	"""A backend was used before ``initialize()``."""

	def __init__(self):
		super().__init__("Backend not initialized. Call initialize() first.")


class KnowledgeBackend(ABC):
	"""Abstract base class for knowledge backends."""

	@abstractmethod
	def initialize(self, knowledge_source: str, config: dict[str, Any]) -> None:
		"""Initialize the backend for a knowledge source."""
		pass

	@abstractmethod
	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		"""Add chunks to the backend. Returns number added."""
		pass

	@abstractmethod
	def delete_chunks(self, input_id: str) -> int:
		"""Delete all chunks for an input. Returns number deleted."""
		pass

	@abstractmethod
	def search(self, query: str, top_k: int = 5, filters: dict[str, Any] | None = None) -> list[ChunkResult]:
		"""Search for relevant chunks."""
		pass

	@abstractmethod
	def clear(self) -> None:
		"""Clear all chunks from the backend."""
		pass

	def check_rebuild_safe(self, embedding_dim: int | None = None) -> None:
		"""Raise, without changing anything, when ``clear()`` followed by a rebuild cannot succeed.

		``embedding_dim`` is the size the embedding model really returns (None if unknown).

		Called before a rebuild wipes the index, so a refusal never costs the source its data.
		"""

	def _require_embedding_dim(self, embedding_dim: int | None) -> None:
		"""Shared check for fixed-width stores: the model's vector size must be the store's."""
		want = int(getattr(self, "dimension", 0) or 0)
		if embedding_dim and want and embedding_dim != want:
			import frappe
			from frappe import _

			frappe.throw(
				_(
					"The embedding model returns {0}-dimension vectors but Vector Dimension is {1}. "
					"Nothing was deleted; set Vector Dimension (or Embedding size) to {0} and rebuild again."
				).format(embedding_dim, want)
			)

	def destroy(self) -> None:
		"""Remove the source's index entirely (chunk text and vectors).

		Default: clear the backend's data. Local-file backends delete their files or
		directory; external stores drop only this source's collection/namespace/rows.
		"""
		self.clear()

	@abstractmethod
	def get_stats(self) -> dict[str, Any]:
		"""Get backend statistics (chunk count, size, etc.)."""
		pass

	def filter_capabilities(self) -> FilterCapabilities:
		"""Advertise which metadata filters this backend honours.

		Default is the legacy contract: flat equality only. Override to widen
		(or return ``NO_FILTERS`` when filters are ignored).
		"""
		return LEGACY_EQUALITY

	def supports_filters(self) -> bool:
		return self.filter_capabilities().supports_filters

	def supports_hybrid_search(self) -> bool:
		return False

	def search_with_filter(
		self,
		query: str,
		top_k: int = 5,
		spec: Any = None,
		scope: Any = None,
	) -> list[ChunkResult]:
		"""Search with a typed filter and an optional mandatory ``scope``.

		``scope`` (permission/tenant restrictions) is AND-ed with the user ``spec`` and
		can never be widened by it. Filters the backend cannot honour raise
		``UnsupportedFilterError``; they are never silently dropped. The default
		implementation serves flat-equality combinations through ``search(filters=...)``.
		"""
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		if not combined.is_flat_equality():
			raise UnsupportedFilterError(f"{type(self).__name__} only supports flat equality filters")
		return self.search(query, top_k=top_k, filters=combined.to_flat_dict() or None)

	def get_chunks(
		self, input_id: str, start: int = 0, limit: int = 20
	) -> tuple[list[ChunkResult], int] | None:
		"""List the stored chunks of one input, in document order.

		Returns ``(page, total)`` (``ChunkResult.metadata["chunk_index"]`` is the
		position), or ``None`` when the backend cannot list chunks. Optional:
		backends that do not override this are reported as "preview unavailable".
		"""
		return None

	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		"""Return schema for backend-specific advanced configuration.

		Each entry is a dict with:
			key, label, type (number|text|boolean|select), default, help_text,
			options? (select only), min/max? (number only), visible_when? ({field: value}).
		"""
		return []


def _discover_backends() -> dict[str, str]:
	"""Return the merged registry of built-in + hooked knowledge backends.

	Built-in backends are loaded first. Each installed app may contribute
	additional backends via the ``huf_knowledge_backends`` hook. The hook value
	must be a dict mapping ``backend_type`` to ``dotted.path.to.Class``; Frappe
	merges dict-valued hooks into a single dict of lists, which
	:func:`_iter_hook_backends` normalises.

	Hook-provided type keys that collide with a built-in key are skipped and
	logged as a warning so external apps cannot shadow HUF's built-ins.
	"""
	backends = dict(_BUILTIN_BACKENDS)

	for app in frappe.get_installed_apps():
		for backend_type, dotted_path in _iter_hook_backends(app):
			if backend_type in _BUILTIN_BACKENDS:
				frappe.logger().warning(
					_(
						"huf_knowledge_backends in app '{0}' tried to override built-in "
						"backend '{1}'; skipping."
					).format(app, backend_type)
				)
				continue
			if backend_type in backends:
				frappe.logger().warning(
					_(
						"huf_knowledge_backends in app '{0}' declares duplicate backend "
						"type '{1}'; keeping first registration."
					).format(app, backend_type)
				)
				continue
			backends[backend_type] = dotted_path

	return backends


def _iter_hook_backends(app: str):
	"""Yield ``(backend_type, dotted_path)`` declared by one app's hook.

	Frappe merges dict-valued hooks into a single dict whose values are lists
	of declared values (one per declaration). The first declaration for a type
	wins. A plain list of dicts is also accepted defensively.
	"""
	app_hooks = frappe.get_hooks("huf_knowledge_backends", app_name=app) or {}

	if isinstance(app_hooks, dict):
		entries = app_hooks.items()
	elif isinstance(app_hooks, list):
		entries = []
		for hook_entry in app_hooks:
			if not isinstance(hook_entry, dict):
				frappe.logger().warning(
					_("huf_knowledge_backends entry in app '{0}' must be a dict; got {1}").format(
						app, type(hook_entry).__name__
					)
				)
				continue
			entries.extend(hook_entry.items())
	else:
		frappe.logger().warning(
			_("huf_knowledge_backends entry in app '{0}' must be a dict; got {1}").format(
				app, type(app_hooks).__name__
			)
		)
		return

	for backend_type, dotted_paths in entries:
		if isinstance(dotted_paths, str):
			dotted_paths = [dotted_paths]
		if not dotted_paths:
			continue
		yield backend_type, dotted_paths[0]


def _get_backend_registry() -> dict[str, str]:
	"""Return the discovered backend registry, cached for the current request."""
	if not getattr(frappe.local, "huf_backend_registry", None):
		frappe.local.huf_backend_registry = _discover_backends()
	return frappe.local.huf_backend_registry


def get_backend(backend_type: str) -> type:
	"""Get backend class by type."""
	backends = _get_backend_registry()

	if backend_type not in backends:
		frappe.throw(_("Unknown backend type: {0}").format(backend_type))

	dotted_path = backends[backend_type]
	backend_class = frappe.get_attr(dotted_path)

	if not isinstance(backend_class, type) or not issubclass(backend_class, KnowledgeBackend):
		frappe.throw(
			_("Knowledge backend '{0}' ({1}) must be a subclass of KnowledgeBackend.").format(
				backend_type, dotted_path
			)
		)

	return backend_class


@frappe.whitelist()
def get_advanced_config_schema(knowledge_type: str) -> list[dict[str, Any]]:
	"""Return the advanced-config schema for a given knowledge backend type."""
	backend_class = get_backend(knowledge_type)
	return backend_class.get_advanced_config_schema()
