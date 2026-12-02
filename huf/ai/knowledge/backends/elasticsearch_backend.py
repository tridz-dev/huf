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

import hashlib
import os
import re
import uuid
from typing import Any
from urllib.parse import urlparse

import frappe
from frappe import _
from frappe.utils import get_files_path

from huf.ai.knowledge.filters import (
	FilterCapabilities,
	FilterSpec,
	Group,
	Leaf,
	UnsupportedFilterError,
	check_supported,
	combine_scope,
)

from . import BackendNotInitializedError, ChunkResult, KnowledgeBackend

try:
	import elasticsearch
	from elasticsearch import helpers as es_helpers

	ES_DEPS_AVAILABLE = True
except ImportError:
	ES_DEPS_AVAILABLE = False

BACKEND_MODES = ("vector", "lexical", "hybrid")
SCORE_KIND = {"vector": "cosine", "lexical": "bm25", "hybrid": "rrf"}
RRF_K = 60
CANDIDATE_FACTOR = 4
MAX_LISTED = 10000
VALID_INDEX_NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,254}$")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# Fields stored at the top level of the document; everything else lives under ``metadata.``.
TOP_FIELDS = frozenset(
	{
		"site_name",
		"knowledge_source",
		"input_id",
		"input_type",
		"chunk_id",
		"source_title",
		"chunk_index",
		"char_start",
		"char_end",
	}
)
VECTOR_FIELD = "embedding"
TEXT_FIELD = "text"
OPERATORS = frozenset({"eq", "ne", "in", "nin", "gt", "gte", "lt", "lte", "between"})
CAPABILITIES = FilterCapabilities(
	operators=OPERATORS, supports_or=True, supports_not=True, typed_numeric=True
)


def sanitize_index_name(raw: str) -> str:
	"""Reduce arbitrary text to the lowercase index-name charset ``[a-z0-9_-]``."""
	return re.sub(r"[^a-z0-9_-]", "_", (raw or "").lower())[:255]


def _mask(message: str, *secrets: str | None) -> str:
	for secret in secrets:
		if secret:
			message = message.replace(secret, "***")
	return message


def _field_path(field: str) -> str:
	return field if field in TOP_FIELDS else f"metadata.{field}"


def _leaf_query(leaf: Leaf) -> dict:
	"""Translate one typed filter leaf to Elasticsearch/OpenSearch query DSL."""
	op, value = leaf.op, leaf.value
	values = value if isinstance(value, tuple) else (value,)
	if any(v is None for v in values):
		raise UnsupportedFilterError("Search engine backends do not support null filter values")
	path = _field_path(leaf.field)
	if op == "eq":
		return {"term": {path: value}}
	if op == "ne":
		return {"bool": {"must_not": [{"term": {path: value}}]}}
	if op == "in":
		return {"terms": {path: list(value)}}
	if op == "nin":
		return {"bool": {"must_not": [{"terms": {path: list(value)}}]}}
	if op in ("gt", "gte", "lt", "lte", "between"):
		for v in values:
			if isinstance(v, bool):
				raise UnsupportedFilterError("Range filters do not accept booleans")
			if isinstance(v, str):
				raise UnsupportedFilterError(
					f"Range filters require numeric values (got text for '{leaf.field}')"
				)
		if op == "between":
			return {"range": {path: {"gte": value[0], "lte": value[1]}}}
		return {"range": {path: {op: value}}}
	raise UnsupportedFilterError(f"Search engine backends do not support filter operator '{op}'")


def spec_to_query(node: Any) -> dict:
	"""Translate a typed filter AST node to a bool query. Groups stay nested."""
	if isinstance(node, Leaf):
		return _leaf_query(node)
	children = [spec_to_query(c) for c in node.children]
	if node.kind == "and":
		return {"bool": {"filter": children}}
	if node.kind == "or":
		return {"bool": {"should": children, "minimum_should_match": 1}}
	if node.kind == "not":
		return {"bool": {"must_not": children}}
	raise UnsupportedFilterError(f"Unknown filter group '{node.kind}'")


def rrf_fuse(rankings: list[list[str]], k: int = RRF_K) -> dict[str, float]:
	"""Reciprocal-rank fusion: ``sum(1 / (k + rank))`` over every ranked list."""
	scores: dict[str, float] = {}
	for ranking in rankings:
		for rank, key in enumerate(ranking, start=1):
			scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
	return scores


class SearchEngineBackend(KnowledgeBackend):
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
	# Config
	# ------------------------------------------------------------------
	@classmethod
	def get_advanced_config_schema(cls) -> list[dict[str, Any]]:
		p, label = cls._prefix, cls._label
		schema = [
			{
				"key": f"{p}_url",
				"label": f"{label} URL",
				"type": "text",
				"default": cls._default_url,
				"help_text": f"{label} server URL (http(s)://host[:port]).",
			},
			{
				"key": f"{p}_auth",
				"label": "Authentication",
				"type": "select",
				"default": "none",
				"options": list(cls._auth_types),
				"help_text": "How to authenticate against the cluster.",
			},
			{
				"key": f"{p}_username",
				"label": "Username",
				"type": "text",
				"default": "",
				"visible_when": {f"{p}_auth": "basic"},
			},
			{
				"key": f"{p}_password",
				"label": "Password",
				"type": "text",
				"default": "",
				"help_text": (
					f"Stored in plaintext in Advanced Configuration; prefer the {p.upper()}_PASSWORD "
					"environment variable on shared systems. Credentials are only sent over HTTPS "
					"(or to localhost)."
				),
				"visible_when": {f"{p}_auth": "basic"},
			},
		]
		if "api_key" in cls._auth_types:
			schema.append(
				{
					"key": f"{p}_api_key",
					"label": "API Key",
					"type": "text",
					"default": "",
					"help_text": f"Encoded API key. The {p.upper()}_API_KEY environment variable is used if empty.",
					"visible_when": {f"{p}_auth": "api_key"},
				}
			)
		schema += cls._extra_schema()
		schema += [
			{
				"key": f"{p}_index",
				"label": "Index Name Override",
				"type": "text",
				"default": "",
				"help_text": (
					"Optional index name (lowercase letters, digits, '_', '-', '.'). Defaults to "
					"huf_<site>_<source>. A shared index is safe: site and source filters are always applied."
				),
			},
			{
				"key": f"{p}_search_mode",
				"label": "Search Mode",
				"type": "select",
				"default": "vector",
				"options": list(BACKEND_MODES),
				"help_text": (
					"vector = kNN cosine, lexical = BM25, hybrid = kNN + BM25 fused with "
					"reciprocal-rank fusion (finds exact-term matches a pure vector query misses)."
				),
			},
			{
				"key": f"{p}_verify_tls",
				"label": "Verify TLS",
				"type": "boolean",
				"default": True,
				"help_text": "Verify the server TLS certificate. Disable only for trusted self-signed setups.",
			},
			{
				"key": f"{p}_ca_certs",
				"label": "CA Certificate Path",
				"type": "text",
				"default": "",
				"help_text": "Optional path to a CA bundle for a private certificate authority.",
			},
		]
		return schema

	@classmethod
	def _extra_schema(cls) -> list[dict[str, Any]]:
		return []

	def _cfg(self, key: str, default: Any = "") -> Any:
		value = self.config.get(f"{self._prefix}_{key}")
		return default if value in (None, "") else value

	def _env(self, name: str) -> str:
		return os.environ.get(f"{self._prefix.upper()}_{name}", "")

	def _validate_config(self) -> None:
		self.url = str(self._cfg("url", self._default_url)).strip()
		self.cloud_id = str(self._cfg("cloud_id", "")).strip()
		self.auth = str(self._cfg("auth", "none")).strip()
		if self.auth not in self._auth_types:
			frappe.throw(
				_("{0} authentication must be one of: {1}").format(self._label, ", ".join(self._auth_types))
			)
		self.username = str(self._cfg("username", "")).strip()
		self.password = str(self._cfg("password", "") or self._env("PASSWORD"))
		self.api_key = str(self._cfg("api_key", "") or self._env("API_KEY")).strip()
		if not self.cloud_id:
			parsed = urlparse(self.url)
			if parsed.scheme not in ("http", "https") or not parsed.hostname:
				frappe.throw(_("{0} URL must be http(s)://host[:port]").format(self._label))
			if self.auth != "none" and parsed.scheme != "https" and parsed.hostname not in LOCAL_HOSTS:
				frappe.throw(
					_("Refusing to send {0} credentials over plain HTTP to a remote host. Use https.").format(
						self._label
					)
				)
		if self.auth == "basic" and not self.username:
			frappe.throw(_("{0} basic authentication requires a username").format(self._label))
		if self.auth == "api_key" and not self.api_key:
			frappe.throw(_("{0} API key authentication requires an API key").format(self._label))
		self.index_name = self._resolve_index_name()
		self.dimension = int(self.config.get("vector_dimension") or 1536)
		if self.dimension <= 0:
			frappe.throw(_("{0} vector dimension must be positive").format(self._label))
		verify = self._cfg("verify_tls", None)
		self.verify_tls = True if verify is None else bool(verify)
		self.ca_certs = str(self._cfg("ca_certs", "")).strip()
		self.search_mode = str(self._cfg("search_mode", "vector")).strip()
		if self.search_mode not in BACKEND_MODES:
			frappe.throw(
				_("{0} search mode must be one of: {1}").format(self._label, ", ".join(BACKEND_MODES))
			)

	def _resolve_index_name(self) -> str:
		override = str(self._cfg("index", "")).strip()
		name = override or sanitize_index_name(f"huf_{frappe.local.site}_{self.knowledge_source}")
		if not VALID_INDEX_NAME.match(name):
			frappe.throw(
				_("{0} index name '{1}' is invalid. Use lowercase letters, digits, '_', '-' or '.'.").format(
					self._label, name
				)
			)
		return name

	@property
	def score_kind(self) -> str:
		return SCORE_KIND[self.search_mode]

	def _secrets(self) -> tuple:
		return (self.password, self.api_key)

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
			self._create_index()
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
	# Write path
	# ------------------------------------------------------------------
	def _doc_id(self, chunk_id: str) -> str:
		"""Per-tenant document id so a shared index never lets chunk ids collide."""
		raw = f"huf:{frappe.local.site}:{self.knowledge_source}:{chunk_id}"
		return hashlib.sha1(raw.encode("utf-8")).hexdigest()  # noqa: S324 - id, not security

	def add_chunks(self, chunks: list[dict[str, Any]]) -> int:
		if not chunks:
			return 0
		if not self._initialized:
			raise BackendNotInitializedError

		from huf.ai.knowledge.embedding import get_embeddings, resolve_embedding_config

		embed_config = resolve_embedding_config(self.knowledge_source)
		embeddings = get_embeddings(
			texts=[c["text"] for c in chunks],
			model=embed_config["model"],
			api_key=embed_config.get("api_key"),
			api_base=embed_config.get("api_base"),
		)
		actions = []
		for chunk, embedding in zip(chunks, embeddings, strict=True):
			chunk_id = chunk.get("chunk_id") or str(uuid.uuid4())
			actions.append(
				{
					"_index": self.index_name,
					"_id": self._doc_id(chunk_id),
					"_source": {
						"site_name": frappe.local.site,
						"knowledge_source": self.knowledge_source,
						"input_id": chunk["input_id"],
						"input_type": chunk["input_type"],
						"chunk_id": chunk_id,
						"source_title": chunk.get("source_title"),
						"chunk_index": chunk.get("chunk_index"),
						"char_start": chunk.get("char_start"),
						"char_end": chunk.get("char_end"),
						TEXT_FIELD: chunk["text"],
						VECTOR_FIELD: list(embedding),
						"metadata": dict(chunk.get("metadata") or {}),
					},
				}
			)
		self._bulk(actions)
		return len(chunks)

	def delete_chunks(self, input_id: str) -> int:
		if not self._initialized:
			raise BackendNotInitializedError
		try:
			return self._raw_delete_by_query(self._scope_query(input_id))
		except Exception as exc:
			frappe.logger().warning(
				f"{self._label} delete_chunks error for {input_id}: {_mask(str(exc), *self._secrets())}"
			)
			raise  # swallowing would let a re-index append duplicates

	def clear(self) -> None:
		if not self._initialized:
			raise BackendNotInitializedError
		try:
			# Scoped delete: never drop an index that other sources/sites may share.
			self._raw_delete_by_query(self._scope_query())
		except Exception as exc:
			frappe.logger().warning(
				f"{self._label} clear error for {self.knowledge_source}: {_mask(str(exc), *self._secrets())}"
			)
			raise

	# ------------------------------------------------------------------
	# Search
	# ------------------------------------------------------------------
	def search(self, query: str, top_k: int = 5, filters: dict[str, Any] | None = None) -> list[ChunkResult]:
		spec = FilterSpec.parse(filters)
		check_supported(spec, self.filter_capabilities(), type(self).__name__)
		return self._search_spec(query, top_k, spec)

	def search_with_filter(self, query: str, top_k: int = 5, spec: Any = None, scope: Any = None):
		combined = combine_scope(scope, spec)
		check_supported(combined, self.filter_capabilities(), type(self).__name__)
		return self._search_spec(query, top_k, combined)

	def _user_filter(self, spec: FilterSpec) -> dict | None:
		return None if spec.is_empty else spec_to_query(spec.root)

	def _search_spec(self, query: str, top_k: int, spec: FilterSpec) -> list[ChunkResult]:
		if not query or not query.strip():
			return []
		if not self._initialized:
			raise BackendNotInitializedError
		top_k = max(int(top_k), 0)
		if not top_k:
			return []
		flt = self._scope_query(user_filter=self._user_filter(spec))
		fetch = top_k if self.search_mode != "hybrid" else top_k * CANDIDATE_FACTOR
		rankings: list[list[dict]] = []
		if self.search_mode in ("vector", "hybrid"):
			rankings.append(self._knn_search(self._embed_query(query), fetch, flt))
		if self.search_mode in ("lexical", "hybrid"):
			rankings.append(self._lexical_search(query, fetch, flt))

		if self.search_mode == "hybrid":
			return self._fuse(rankings, top_k)
		return [self._hit_to_result(h, h.get("_score") or 0.0) for h in rankings[0][:top_k]]

	def _embed_query(self, query: str) -> list[float]:
		from huf.ai.knowledge.embedding import get_embedding, resolve_embedding_config

		embed_config = resolve_embedding_config(self.knowledge_source)
		return get_embedding(
			text=query,
			model=embed_config["model"],
			api_key=embed_config.get("api_key"),
			api_base=embed_config.get("api_base"),
		)

	def _lexical_search(self, query: str, k: int, flt: dict) -> list[dict]:
		body = {
			"size": k,
			"_source": {"excludes": [VECTOR_FIELD]},
			"query": {"bool": {"filter": flt["bool"]["filter"], "must": [{"match": {TEXT_FIELD: query}}]}},
		}
		return self._raw_search(body)["hits"]["hits"]

	def _fuse(self, rankings: list[list[dict]], top_k: int) -> list[ChunkResult]:
		by_id: dict[str, dict] = {}
		for ranking in rankings:
			for hit in ranking:
				by_id.setdefault(hit["_id"], hit)
		scores = rrf_fuse([[h["_id"] for h in r] for r in rankings])
		ordered = sorted(scores, key=lambda i: (-scores[i], by_id[i]["_source"].get("chunk_id") or ""))
		return [self._hit_to_result(by_id[i], scores[i]) for i in ordered[:top_k]]

	def _hit_to_result(self, hit: dict, score: float) -> ChunkResult:
		src = hit.get("_source") or {}
		metadata = dict(src.get("metadata") or {})
		metadata["input_id"] = src.get("input_id")
		metadata["input_type"] = src.get("input_type")
		for key in ("chunk_index", "char_start", "char_end"):
			if src.get(key) is not None:
				metadata[key] = src[key]
		return ChunkResult(
			chunk_id=src.get("chunk_id") or hit.get("_id", ""),
			text=src.get(TEXT_FIELD) or "",
			title=src.get("source_title"),
			score=float(score),
			source=src.get("input_id"),
			metadata=metadata,
			score_kind=self.score_kind,
		)

	# ------------------------------------------------------------------
	# Listing / stats / health
	# ------------------------------------------------------------------
	def get_chunks(self, input_id: str, start: int = 0, limit: int = 20):
		from .chunk_listing import page_chunks, to_result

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

	def _create_index(self) -> None:
		body = self._index_body()
		try:
			self.client.indices.create(index=self.index_name, mappings=body["mappings"])
		except elasticsearch.BadRequestError as exc:  # lost a creation race with another worker
			if "resource_already_exists" not in str(exc):
				raise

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
