# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Pinecone serverless backend using the LlamaIndex adapter."""

import os
import re
import time
from typing import Any

import frappe
from frappe import _

from huf.ai.knowledge.filters import FilterCapabilities
from huf.ai.knowledge.library.pinecone_host import index_host_for, normalize_pinecone_host
from huf.ai.knowledge.library.pinecone_listing import filtered_ids, filtered_nodes

from . import BackendNotInitializedError, ChunkResult, KnowledgeBackend
from .llamaindex_base import COMPARISON_OPERATORS, LLAMAINDEX_AVAILABLE, LlamaIndexBackend

try:
	from llama_index.vector_stores.pinecone import PineconeVectorStore
	from pinecone import Pinecone, ServerlessSpec

	PINECONE_DEPS_AVAILABLE = True
except ImportError:
	PINECONE_DEPS_AVAILABLE = False


# Pinecone index names: lowercase alphanumerics and hyphens, 1-45 chars,
# starting and ending with an alphanumeric.
VALID_INDEX_NAME = re.compile(r"^[a-z0-9]([a-z0-9-]{0,43}[a-z0-9])?$")
INDEX_NAME_RULE_MESSAGE = (
	"Index names use lowercase letters, numbers and hyphens, up to 45 characters, "
	"and cannot start or end with a hyphen."
)


def is_valid_index_name(name: Any) -> bool:
	"""True if ``name`` satisfies Pinecone's index naming rule."""
	return isinstance(name, str) and bool(VALID_INDEX_NAME.fullmatch(name))

# Clouds supported by Pinecone's ServerlessSpec.
PINECONE_CLOUDS = ("aws", "gcp", "azure")

# Upper bound for the metadata-filter count query run before delete_chunks;
# Pinecone caps query top_k at 10000 on serverless indexes.
COUNT_QUERY_LIMIT = 10000

# Pinecone allows at most 1000 ids per delete request.
DELETE_BATCH_SIZE = 1000

# Backoff (about 7s in total) while a re-query still returns only vectors that were already deleted.
DELETE_RECHECK_DELAYS = (0.5, 1.0, 1.5, 2.0, 2.0)


def _stat_get(obj: Any, key: str, default: Any = 0) -> Any:
	"""Read a stat key from a Pinecone response object (attribute or dict-style)."""
	if isinstance(obj, dict):
		return obj.get(key, default)
	return getattr(obj, key, default)


class PineconeBackend(LlamaIndexBackend, KnowledgeBackend):
	"""Pinecone (cloud-only, serverless) backend for HUF knowledge storage.

	This mirrors the PGVector backend pattern: HUF resolves and generates
	embeddings, while LlamaIndex owns the vector-store adapter behavior.

	Isolation: a single Pinecone index can be shared by many sites and
	knowledge sources — each source is pinned to its own namespace (default:
	scrubbed ``<site>_<source>``), and ``site_name`` / ``knowledge_source``
	metadata filters are applied on top of the namespace as a second guard.
	"""

	_backend_type = "pinecone"
	# Pinecone metadata filter: $eq/$ne/$in/$nin, numeric $gt..$lte, $and/$or, no NOT.
	_filter_capabilities = FilterCapabilities(
		operators=COMPARISON_OPERATORS, supports_or=True, typed_numeric=True,
	)

	def __init__(self):
		super().__init__()
		self.api_key = None
		self.index_name = None
		self.namespace = None
		self.dimension = 1536
		self.cloud = "aws"
		self.region = "us-east-1"
		self.host = None
		self._client = None
		# Teardown sets this False so destroying a source never creates an index.
		self.create_index_if_missing = True
		self._index_missing = False

	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		return [
			{
				"key": "pinecone_api_key",
				"label": "Pinecone API Key",
				"type": "text",
				"secret": True,
				"default": "",
				"help_text": (
					"Pinecone API key from app.pinecone.io. Values in Advanced Config are "
					"stored as plaintext — prefer the PINECONE_API_KEY environment "
					"variable on shared systems."
				),
			},
			{
				"key": "pinecone_index_name",
				"label": "Pinecone Index Name",
				"type": "text",
				"default": "",
				"pattern": VALID_INDEX_NAME.pattern,
				"pattern_message": INDEX_NAME_RULE_MESSAGE,
				"help_text": (
					"Pinecone serverless index name: lowercase letters, numbers, and "
					"hyphens only (max 45 characters). Created automatically with this "
					"source's vector dimension and cosine metric if it does not exist."
				),
			},
			{
				"key": "pinecone_host",
				"label": "Pinecone host",
				"type": "text",
				"default": "",
				"help_text": (
					"Optional. Leave empty for Pinecone cloud. Set to host:port or "
					"http(s)://host:port for Pinecone Local or a private endpoint "
					"(e.g. http://localhost:5080)."
				),
			},
			{
				"key": "pinecone_namespace",
				"label": "Pinecone Namespace",
				"type": "text",
				"default": "",
				"help_text": (
					"Namespace isolating this knowledge source's vectors inside the "
					"shared index. Defaults to a per-site, per-source namespace; keep "
					"it stable after indexing."
				),
			},
			{
				"key": "pinecone_cloud",
				"label": "Pinecone Cloud",
				"type": "select",
				"default": "aws",
				"options": ["aws", "gcp", "azure"],
				"help_text": (
					"Cloud provider for the serverless index. Only applies when the index is first created."
				),
			},
			{
				"key": "pinecone_region",
				"label": "Pinecone Region",
				"type": "text",
				"default": "us-east-1",
				"help_text": (
					"Cloud region for the serverless index (e.g. us-east-1, eu-west-1). "
					"Only applies when the index is first created."
				),
			},
		]

	def _check_dependencies(self) -> None:
		if not LLAMAINDEX_AVAILABLE or not PINECONE_DEPS_AVAILABLE:
			frappe.throw(
				_(
					"llama-index-vector-stores-pinecone is required for pinecone knowledge sources. "
					"Install it with: pip install llama-index-vector-stores-pinecone"
				)
			)

	def _validate_config(self) -> None:
		self.api_key = self.config.get("pinecone_api_key") or os.environ.get("PINECONE_API_KEY")
		if not self.api_key:
			frappe.throw(
				_(
					"Pinecone API key is required. Set pinecone_api_key in Advanced Config "
					"or the PINECONE_API_KEY environment variable."
				)
			)

		self.index_name = self.config.get("pinecone_index_name")
		if not is_valid_index_name(self.index_name):
			frappe.throw(_(INDEX_NAME_RULE_MESSAGE))

		self.host = normalize_pinecone_host(self.config.get("pinecone_host"))
		self.namespace = self.config.get("pinecone_namespace") or self._default_namespace()

		self.dimension = int(self.config.get("vector_dimension") or 1536)
		if self.dimension <= 0:
			frappe.throw(_("Pinecone vector dimension must be positive"))

		self.cloud = (self.config.get("pinecone_cloud") or "aws").lower()
		if self.cloud not in PINECONE_CLOUDS:
			frappe.throw(_("Pinecone cloud must be one of: {0}").format(", ".join(PINECONE_CLOUDS)))
		self.region = self.config.get("pinecone_region") or "us-east-1"

	def _default_namespace(self) -> str:
		"""Per-site, per-source namespace used when none is configured."""
		return f"{frappe.scrub(frappe.local.site)}_{frappe.scrub(self.knowledge_source)}"

	def _create_vector_store(self) -> Any:
		self._client = Pinecone(api_key=self.api_key, **({"host": self.host} if self.host else {}))
		if not self.create_index_if_missing and not self._client.has_index(self.index_name):
			self._index_missing = True
			return None
		self._ensure_index()
		return PineconeVectorStore(
			pinecone_index=self._open_index(),
			namespace=self.namespace,
		)

	def _open_index(self) -> Any:
		if not self.host:
			return self._client.Index(self.index_name)
		described = _stat_get(self._client.describe_index(self.index_name), "host", None)
		return self._client.Index(host=index_host_for(self.host, described) or self.host)

	def _ensure_index(self) -> None:
		"""Create the serverless index if missing; validate dimension if present."""
		if not self._client.has_index(self.index_name):
			self._client.create_index(
				name=self.index_name,
				dimension=self.dimension,
				metric="cosine",
				spec=ServerlessSpec(cloud=self.cloud, region=self.region),
			)
			return

		existing_dimension = int(_stat_get(self._client.describe_index(self.index_name), "dimension", 0))
		if existing_dimension and existing_dimension != self.dimension:
			frappe.throw(
				_(
					"Pinecone index '{0}' has dimension {1}, but this Knowledge Source is "
					"configured for dimension {2}. Point the source at another index (or "
					"recreate the index) so the dimensions match."
				).format(self.index_name, existing_dimension, self.dimension)
			)

	def _prepare_document(self, document: Any, chunk: dict[str, Any]) -> None:
		"""Link the vector to its input so the store records a real doc id, not 'None'."""
		from llama_index.core.schema import NodeRelationship, RelatedNodeInfo

		document.relationships[NodeRelationship.SOURCE] = RelatedNodeInfo(node_id=str(chunk["input_id"]))

	def destroy(self) -> None:
		"""Empty this source's namespace; a missing index means there is nothing to remove."""
		if self._index_missing or self.vector_store is None:
			return
		try:
			self.clear()
		except Exception as exc:
			if "not found" in str(exc).lower() or getattr(exc, "status", None) == 404:
				return
			raise

	def _build_chunk_metadata(self, chunk: dict[str, Any], chunk_id: str) -> dict[str, Any]:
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

	def delete_chunks(self, input_id: str) -> int:
		if not self._initialized:
			raise RuntimeError("Backend not initialized. Call initialize() first.")

		from llama_index.core.vector_stores.types import ExactMatchFilter, MetadataFilters

		filters = MetadataFilters(
			filters=[
				ExactMatchFilter(key="site_name", value=frappe.local.site),
				ExactMatchFilter(key="knowledge_source", value=self.knowledge_source),
				ExactMatchFilter(key="input_id", value=input_id),
			]
		)
		try:
			# Serverless and starter indexes reject delete-by-metadata-filter (HTTP 400), so list the matching
			# ids with a metadata-filter query and delete them by id. Deletes report no count either.
			index = self.vector_store._pinecone_index
			namespace = self.vector_store.namespace
			seen: set[str] = set()
			stale_rounds = 0
			while True:
				ids = filtered_ids(self.vector_store, filters, COUNT_QUERY_LIMIT, self.dimension)
				if not ids:
					break  # truly empty: every matching vector is gone
				fresh = [i for i in ids if i not in seen]
				if fresh:
					for start in range(0, len(fresh), DELETE_BATCH_SIZE):
						index.delete(ids=fresh[start : start + DELETE_BATCH_SIZE], namespace=namespace)
					seen.update(fresh)
					stale_rounds = 0
					continue
				# Only ids we already deleted came back: serverless deletes are eventually consistent (and a page of
				# 10000 may hide more). That is "not drained yet", never "done"; back off and look again, bounded.
				# Failing is right here, since re-indexing would otherwise append duplicates.
				if stale_rounds >= len(DELETE_RECHECK_DELAYS):
					raise RuntimeError(f"Pinecone still holds {len(ids)} of {len(seen)} chunks after delete")
				time.sleep(DELETE_RECHECK_DELAYS[stale_rounds])
				stale_rounds += 1
			return len(seen)
		except Exception as exc:
			frappe.logger().warning(f"Pinecone delete_chunks error for {input_id}: {exc!s}")
			# Propagate: swallowing would let add_chunks append duplicates on re-index.
			raise

	def get_chunks(self, input_id: str, start: int = 0, limit: int = 20):
		from llama_index.core.vector_stores.types import ExactMatchFilter, MetadataFilters

		from .chunk_listing import page_chunks, to_result

		if not self._initialized:
			raise BackendNotInitializedError
		filters = MetadataFilters(
			filters=[
				ExactMatchFilter(key="site_name", value=frappe.local.site),
				ExactMatchFilter(key="knowledge_source", value=self.knowledge_source),
				ExactMatchFilter(key="input_id", value=input_id),
			]
		)
		nodes = filtered_nodes(self.vector_store, filters, COUNT_QUERY_LIMIT, self.dimension)
		chunks = []
		for node in nodes:
			meta = dict(node.metadata or {})
			chunks.append(
				to_result(meta.get("chunk_id") or node.id_, node.text, meta, meta.get("source_title"))
			)
		return page_chunks(chunks, start, limit)

	def clear(self) -> None:
		if not self._initialized:
			raise RuntimeError("Backend not initialized. Call initialize() first.")

		try:
			# The adapter's clear() deletes every vector in this namespace only.
			self.vector_store.clear()
		except Exception as exc:
			frappe.logger().warning(f"Pinecone clear error for {self.knowledge_source}: {exc!s}")
			raise

	def get_stats(self) -> dict[str, Any]:
		stats = {
			"backend_type": "pinecone",
			"knowledge_source": self.knowledge_source,
			"index_name": self.index_name,
			"namespace": self.namespace,
			"initialized": self._initialized,
			"vector_dimension": self.dimension,
			"chunk_count": 0,
			"index_vector_count": 0,
			"size_bytes": 0,
		}

		if self._initialized and self.vector_store:
			try:
				index_stats = self.vector_store.client.describe_index_stats()
				stats["index_vector_count"] = int(_stat_get(index_stats, "total_vector_count", 0) or 0)
				namespace_stats = _stat_get(index_stats, "namespaces", None) or {}
				if self.namespace in namespace_stats:
					stats["chunk_count"] = int(
						_stat_get(namespace_stats[self.namespace], "vector_count", 0) or 0
					)
			except Exception as exc:
				frappe.logger().warning(f"Pinecone get_stats error for {self.knowledge_source}: {exc!s}")

		return stats
