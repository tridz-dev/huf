# Copyright (c) 2025, Huf and contributors
# For license information, please see license.txt

"""Elasticsearch backend (plus the shared search-engine base used by OpenSearch).

Unlike the other vector backends this one talks to the official client
directly instead of going through the LlamaIndex adapter: the adapter only
honours equality filters (it silently drops operators) and drives an asyncio
loop, neither of which is acceptable for a tenant-isolation boundary. HUF still
generates the embeddings; the engine only stores and searches them.

Tenant isolation:

* Default: one index per knowledge source, ``huf_<site>_<source>`` (sanitized).
* An index name override may point several sources/sites at one shared index.
  Every write carries ``site_name`` + ``knowledge_source`` and every search,
  count, list, delete and clear is AND-ed with those two filters (applied as
  a kNN pre-filter, never a post-filter).

Search modes (``<prefix>_search_mode``): ``vector`` (default, ``score_kind``
``cosine``), ``lexical`` (BM25) and ``hybrid`` (kNN + BM25 fused client-side with
reciprocal-rank fusion, ``score_kind`` ``rrf``). RRF is fused in HUF, so it works
on every Elasticsearch license tier. Only the client library is used here; the
Elasticsearch server license (Elastic License 2.0 / SSPL / AGPL) differs from
OpenSearch (Apache 2.0) and is the operator's concern, not HUF's.
"""

from typing import Any

import frappe
from frappe import _

from huf.ai.knowledge.filters import (  # noqa: F401
	FilterCapabilities,
	FilterSpec,
	Group,
	Leaf,
	UnsupportedFilterError,
	check_supported,
	combine_scope,
)

from .. import BackendNotInitializedError, ChunkResult, KnowledgeBackend  # noqa: F401
from .config_mixin import SearchEngineConfigMixin
from .helpers import (  # noqa: F401  (re-exported: tests and OpenSearch import these from here)
	BACKEND_MODES,
	CANDIDATE_FACTOR,
	CAPABILITIES,
	LOCAL_HOSTS,
	MAX_LISTED,
	OPERATORS,
	RRF_K,
	SCORE_KIND,
	TEXT_FIELD,
	TOP_FIELDS,
	VALID_INDEX_NAME,
	VECTOR_FIELD,
	_field_path,
	_leaf_query,
	_mask,
	rrf_fuse,
	sanitize_index_name,
	spec_to_query,
)
from .ops_mixin import SearchEngineOpsMixin

try:
	import elasticsearch
	from elasticsearch import helpers as es_helpers

	ES_DEPS_AVAILABLE = True
except ImportError:
	ES_DEPS_AVAILABLE = False


class SearchEngineBackend(SearchEngineConfigMixin, SearchEngineOpsMixin, KnowledgeBackend):
	"""Shared implementation for Elasticsearch and OpenSearch (dialect hooks below)."""

	_backend_type = "elasticsearch"
	_prefix = "elasticsearch"
	_label = "Elasticsearch"
	_auth_types: tuple[str, ...] = ("none", "basic", "api_key")
	_default_url = "http://localhost:9200"

	def __init__(self):
		self.knowledge_source = None
		self.config: dict[str, Any] = {}
		self._initialized = False
		self.client = None
		self.url = None
		self.index_name = None
		self.dimension = 1536
		self.auth = "none"
		self.username = ""
		self.password = ""
		self.api_key = ""
		self.cloud_id = ""
		self.verify_tls = True
		self.ca_certs = ""
		self.search_mode = "vector"

	# ------------------------------------------------------------------
	# Dialect hooks
	# ------------------------------------------------------------------
	def _check_dependencies(self) -> None:
		raise NotImplementedError

	def _create_client(self) -> Any:
		raise NotImplementedError

	def _index_body(self) -> dict:
		raise NotImplementedError

	def _knn_search(self, vector: list[float], k: int, flt: dict) -> list[dict]:
		raise NotImplementedError

	def _raw_search(self, body: dict) -> dict:
		raise NotImplementedError

	def _raw_count(self, query: dict) -> int:
		raise NotImplementedError

	def _raw_delete_by_query(self, query: dict) -> int:
		raise NotImplementedError

	def _bulk(self, actions: list[dict]) -> int:
		raise NotImplementedError

	def _existing_dimension(self) -> int:
		raise NotImplementedError

	def _index_exists(self) -> bool:
		raise NotImplementedError

	def _create_index(self) -> None:
		raise NotImplementedError

	def _ping(self) -> None:
		raise NotImplementedError

	# ------------------------------------------------------------------
	# Lifecycle
	# ------------------------------------------------------------------
	def initialize(self, knowledge_source: str, config: dict[str, Any]) -> None:
		self._check_dependencies()
		self.knowledge_source = knowledge_source
		self.config = config or {}
		self._validate_config()
		self.client = self._create_client()
		self._ensure_index()
		self._initialized = True

	def _ensure_index(self) -> None:
		if not self._index_exists():
			self._created_index = bool(self._create_index())
			return
		existing = self._existing_dimension()
		if existing and existing != self.dimension:
			frappe.throw(
				_(
					"{0} index '{1}' has dimension {2}, but this Knowledge Source is "
					"configured for dimension {3}."
				).format(self._label, self.index_name, existing, self.dimension)
			)

	def _mapping_properties(self) -> dict:
		keyword = {"type": "keyword"}
		return {
			"site_name": keyword,
			"knowledge_source": keyword,
			"input_id": keyword,
			"input_type": keyword,
			"chunk_id": keyword,
			"source_title": keyword,
			"chunk_index": {"type": "integer"},
			"char_start": {"type": "integer"},
			"char_end": {"type": "integer"},
			TEXT_FIELD: {"type": "text"},
			"metadata": {
				"type": "object",
				"dynamic": True,
			},
		}

	_DYNAMIC_TEMPLATES = [  # noqa: RUF012
		{
			"metadata_strings": {
				"path_match": "metadata.*",
				"match_mapping_type": "string",
				"mapping": {"type": "keyword"},
			}
		}
	]

	# ------------------------------------------------------------------
	# Scope / filters
	# ------------------------------------------------------------------
	def _scope_pairs(self, input_id: str | None = None) -> list[tuple[str, Any]]:
		pairs = [("site_name", frappe.local.site), ("knowledge_source", self.knowledge_source)]
		if input_id is not None:
			pairs.append(("input_id", input_id))
		return pairs

	def _scope_filters(self, input_id: str | None = None) -> list[dict]:
		return [{"term": {k: v}} for k, v in self._scope_pairs(input_id)]

	def _scope_query(self, input_id: str | None = None, user_filter: dict | None = None) -> dict:
		flt = self._scope_filters(input_id)
		if user_filter:
			flt.append(user_filter)
		return {"bool": {"filter": flt}}

	def filter_capabilities(self) -> FilterCapabilities:
		return CAPABILITIES

	def supports_filters(self) -> bool:
		return True

	def supports_hybrid_search(self) -> bool:
		return self.search_mode == "hybrid"

	# ------------------------------------------------------------------
	# Listing / stats / health
	# ------------------------------------------------------------------
	def get_chunks(self, input_id: str, start: int = 0, limit: int = 20):
		from ..chunk_listing import page_chunks, to_result

		if not self._initialized:
			raise BackendNotInitializedError
		body = {
			"size": MAX_LISTED,
			"_source": {"excludes": [VECTOR_FIELD]},
			"query": self._scope_query(input_id),
			"sort": [{"chunk_index": {"order": "asc", "missing": "_last"}}],
		}
		hits = self._raw_search(body)["hits"]["hits"]
		chunks = []
		for hit in hits:
			src = hit.get("_source") or {}
			meta = {k: src[k] for k in ("chunk_index", "char_start", "char_end") if src.get(k) is not None}
			chunks.append(to_result(src.get("chunk_id"), src.get(TEXT_FIELD), meta, src.get("source_title")))
		return page_chunks(chunks, start, limit)

	def _count_scoped(self) -> int:
		if not self.client:
			return 0
		try:
			return int(self._raw_count(self._scope_query()))
		except Exception as exc:
			frappe.logger().warning(
				f"{self._label} count failed for {self.knowledge_source}: {_mask(str(exc), *self._secrets())}"
			)
			return 0

	def get_stats(self) -> dict[str, Any]:
		# Credentials are intentionally never included.
		return {
			"backend_type": self._backend_type,
			"knowledge_source": self.knowledge_source,
			"index_name": self.index_name,
			"initialized": self._initialized,
			"vector_dimension": self.dimension,
			"search_mode": self.search_mode,
			"score_kind": self.score_kind,
			"chunk_count": self._count_scoped(),
			"size_bytes": 0,
		}

	def test_connection(self) -> tuple[bool, str]:
		"""Probe the cluster without writing anything."""
		try:
			client = self.client or self._create_client()
			self.client = client
			self._ping()
			return (True, "Connected")
		except Exception as exc:
			return (False, _mask(str(exc), *self._secrets()))

	def discard_created_index(self) -> None:
		"""Best-effort: drop the index only if this instance created it (used by Test connection)."""
		if not getattr(self, "_created_index", False):
			return
		try:
			self.client.indices.delete(index=self.index_name)
			self._created_index = False
		except Exception as exc:  # noqa: BLE001 - never mask the real result
			frappe.logger().debug(f"{self._label} probe index cleanup skipped: {exc!s}")

	def health_check(self) -> tuple[bool, str]:
		if not self._initialized:
			return (False, "Backend not initialized")
		return self.test_connection()


class ElasticsearchBackend(SearchEngineBackend):
	"""Elasticsearch 8.x dense-vector backend."""

	_backend_type = "elasticsearch"
	_prefix = "elasticsearch"
	_label = "Elasticsearch"
	_auth_types = ("none", "basic", "api_key")

	@classmethod
	def _extra_schema(cls) -> list[dict[str, Any]]:
		return [
			{
				"key": "elasticsearch_cloud_id",
				"label": "Elastic Cloud ID",
				"type": "text",
				"default": "",
				"help_text": "Optional Elastic Cloud deployment id. When set, the URL is ignored.",
			}
		]

	def _check_dependencies(self) -> None:
		if not ES_DEPS_AVAILABLE:
			frappe.throw(
				_(
					"The elasticsearch client is required for elasticsearch knowledge sources. "
					"Install it with: pip install 'elasticsearch>=8.13,<9' (or the huf extra: pip install 'huf[search-engines]')"
				)
			)

	def _create_client(self) -> Any:
		kwargs: dict[str, Any] = {"verify_certs": self.verify_tls}
		if self.cloud_id:
			kwargs["cloud_id"] = self.cloud_id
		else:
			kwargs["hosts"] = [self.url]
		if self.ca_certs:
			kwargs["ca_certs"] = self.ca_certs
		if self.auth == "basic":
			kwargs["basic_auth"] = (self.username, self.password)
		elif self.auth == "api_key":
			kwargs["api_key"] = self.api_key
		if not self.verify_tls:
			kwargs["ssl_show_warn"] = False
		return elasticsearch.Elasticsearch(**kwargs)

	def _index_body(self) -> dict:
		return {
			"mappings": {
				"dynamic_templates": self._DYNAMIC_TEMPLATES,
				"properties": {
					**self._mapping_properties(),
					VECTOR_FIELD: {
						"type": "dense_vector",
						"dims": self.dimension,
						"index": True,
						"similarity": "cosine",
					},
				},
			}
		}

	def _index_exists(self) -> bool:
		return bool(self.client.indices.exists(index=self.index_name))

	def _create_index(self) -> bool:
		"""True only if this call created the index (False when another worker won the race)."""
		body = self._index_body()
		try:
			self.client.indices.create(index=self.index_name, mappings=body["mappings"])
		except elasticsearch.BadRequestError as exc:  # lost a creation race with another worker
			if "resource_already_exists" not in str(exc):
				raise
			return False
		return True

	def _existing_dimension(self) -> int:
		try:
			mapping = self.client.indices.get_mapping(index=self.index_name)
			props = next(iter(mapping.body.values()))["mappings"]["properties"]
			return int(props[VECTOR_FIELD].get("dims") or 0)
		except Exception:
			return 0

	def _ping(self) -> None:
		self.client.info()

	def _knn_search(self, vector: list[float], k: int, flt: dict) -> list[dict]:
		response = self.client.search(
			index=self.index_name,
			knn={
				"field": VECTOR_FIELD,
				"query_vector": vector,
				"k": k,
				"num_candidates": max(k * 5, 50),
				"filter": flt,
			},
			size=k,
			source_excludes=[VECTOR_FIELD],
		)
		return response["hits"]["hits"]

	def _raw_search(self, body: dict) -> dict:
		kwargs = dict(body)
		source = kwargs.pop("_source", None)
		if source and "excludes" in source:
			kwargs["source_excludes"] = source["excludes"]
		return self.client.search(index=self.index_name, **kwargs)

	def _raw_count(self, query: dict) -> int:
		return self.client.count(index=self.index_name, query=query)["count"]

	def _raw_delete_by_query(self, query: dict) -> int:
		response = self.client.delete_by_query(
			index=self.index_name, query=query, refresh=True, conflicts="proceed"
		)
		return int(response.get("deleted", 0))

	def _bulk(self, actions: list[dict]) -> int:
		ok, _errors = es_helpers.bulk(self.client, actions, refresh=True, raise_on_error=True)
		return ok
